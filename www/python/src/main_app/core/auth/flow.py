"""
AuthFlowService — orchestrates login, OAuth callback, and logout.

Keeps HTTP concerns (flash, redirect construction, rate limits) in the
route layer. This service owns session state, OAuth handshake steps,
token persistence, and cookie signing.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any
from urllib.parse import urlencode

from flask import g, make_response, redirect, session, url_for
from mwoauth import AccessToken
from werkzeug.wrappers import Response as WerkzeugResponse

from ...config import Settings
from ...database import db_session
from ...database.services import UsersDbService
from ..cookies import SignedTokenService
from .auth_exceptions import OAuthCallbackError, OAuthIdentityError
from .auth_service import OAuthService
from .mapping import CallbackResult, LoginStartResult, LogoutResult
from .token_manager import TokenManager

logger = logging.getLogger(__name__)


class AuthFlowService:
    """High-level orchestration for the OAuth login lifecycle."""

    def __init__(
        self,
        app_settings: Settings | None = None,
        oauth_service: OAuthService | None = None,
        token_manager: TokenManager | None = None,
        user_svc: UsersDbService | None = None,
        token_signer: SignedTokenService | None = None,
    ) -> None:
        self.token_manager = token_manager or TokenManager()
        self.user_svc = user_svc or UsersDbService(session=db_session)
        self.token_signer = token_signer or SignedTokenService()

        self.app_settings = app_settings or Settings.load()
        self.oauth_service = oauth_service or OAuthService(
            consumer_key=self.app_settings.oauth.consumer_key,
            consumer_secret=self.app_settings.oauth.consumer_secret,
            oauth_mwuri=self.app_settings.oauth.mw_uri,
            user_agent=self.app_settings.other.user_agent,
        )
        self.request_secret_key = self.app_settings.sessions.request_secret_key
        self.request_token_key = self.app_settings.sessions.request_token_key
        self.oauth_state_nonce = self.app_settings.sessions.state_key
        self.cookie_settings = self.app_settings.cookie

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    def build_callback_url(self, signed_state: str) -> str:
        # request_token_key might not be `state`
        data = {
            self.request_token_key: signed_state,
        }
        return url_for(
            "auth.callback",
            _external=True,
            **data,
            # state=signed_state,
        )

    def start_login(
        self,
    ) -> LoginStartResult:
        """
        Begin OAuth flow.
        Stores request token + secret and state nonce in the session.
        """
        state_nonce = secrets.token_urlsafe(32)
        session[self.oauth_state_nonce] = state_nonce

        signed_state = self.token_signer.sign_state_token(state_nonce)
        callback_url = self.build_callback_url(signed_state)

        logger.debug("callback_url: %s", callback_url)
        try:
            auth_url, request_token, request_secret = self.oauth_service.create_authorization_url(callback_url)
            logger.info("OAuth login started successfully, redirecting to MediaWiki")
        except (RuntimeError, Exception):
            logger.exception("Failed to start OAuth login")
            return LoginStartResult.failed("Failed to initiate OAuth login")

        # ------------------
        # Store request token in session for the callback step
        session[self.request_token_key] = request_token  # pyright: ignore[reportArgumentType]
        session[self.request_secret_key] = request_secret

        logger.debug("OAuth request token stored in session")
        logger.info("OAuth login started successfully, redirecting to MediaWiki")

        return LoginStartResult(success=True, redirect_url=auth_url)

    # ------------------------------------------------------------------
    # Callback
    # ------------------------------------------------------------------

    def complete_callback(
        self,
        request_args: dict[str, Any],
        post_login_redirect: str,
    ) -> CallbackResult:
        """
        Validate state, exchange verifier for access token, identify user,
        persist credentials, set session + cookie.
        """
        # 1. State verification
        state_error = self._verify_oauth_state(request_args.get(self.request_token_key))
        if state_error:
            return state_error

        # 2. Request token + verifier
        oauth_verifier = request_args.get("oauth_verifier")
        request_token = session.pop(self.request_token_key, None)
        request_secret = session.pop(self.request_secret_key, None)

        if not request_token or not request_secret or not oauth_verifier:
            logger.warning("OAuth callback failed: missing request token or verifier")
            return CallbackResult.failed("Invalid OAuth verifier")

        # 3. Exchange for access token
        query_string = urlencode(request_args)
        try:
            token_data: AccessToken = self.oauth_service.fetch_access_token(
                query_string=query_string,
                oauth_token=request_token,
                oauth_token_secret=request_secret,
            )
        except OAuthCallbackError as exc:
            logger.exception("OAuth callback failed: %s", exc)
            return CallbackResult.failed(str(exc))
        except Exception as exc:
            logger.exception("OAuth callback failed: %s", exc)
            return CallbackResult.failed("OAuth login failed. Please try again.")

        # 4. Identify user
        try:
            identity = self.oauth_service.identify(token_data)
        except OAuthIdentityError:
            logger.exception("OAuth identity verification failed")
            return CallbackResult.failed("Failed to verify OAuth identity")
        except OAuthCallbackError as exc:
            logger.exception("OAuth callback failed: %s", exc)
            return CallbackResult.failed(str(exc))

        username = identity.get("username") or identity.get("name") or ""
        if not username:
            logger.error("OAuth callback failed: missing username in identity")
            return CallbackResult.failed("Missing username in OAuth identity")

        # 5. Resolve / create user record
        try:
            user_id = self._resolve_user_id_db(username)
        except Exception as exc:
            logger.exception("Failed to resolve user ID: %s", exc)
            return CallbackResult.failed("Failed to resolve user ID")

        # 6. Persist encrypted token
        saved_token = self.token_manager.save_token(
            user_id=user_id,
            access_token=token_data.key,
            access_secret=token_data.secret,
        )
        if saved_token is None:
            logger.error("OAuth callback failed while saving user credentials")
            return CallbackResult.failed("Failed to save user credentials")

        user_record = self.token_manager.get_authenticated_user(user_id)
        if not user_record:
            logger.error("OAuth callback failed while saving user credentials")
            return CallbackResult.failed("Failed to load user credentials")

        # 7. Session + response cookies
        session["uid"] = user_id
        session["username"] = username

        # Set response and cookies
        response = make_response(redirect(post_login_redirect))
        self._set_auth_cookie(user_id, response)

        g._current_user = user_record

        return CallbackResult(success=True, response=response)

    def _verify_oauth_state(self, returned_state: str | None) -> CallbackResult | None:
        expected_state = session.pop(self.oauth_state_nonce, None)
        if not expected_state:
            logger.warning("OAuth callback failed: missing expected state token in session")
            return CallbackResult.failed("Missing expected OAuth state token")

        if not returned_state:
            logger.warning("OAuth callback failed: missing returned state")
            return CallbackResult.failed("Missing returned OAuth state token")

        verified_state = self.token_signer.verify_state_token(returned_state)
        if verified_state != expected_state:
            logger.warning("OAuth callback failed: state mismatch")
            return CallbackResult.failed("oauth-state-mismatch")
        return None

    def _resolve_user_id_db(self, username: str) -> int:
        """Return the user_id for ``username``, creating a UserRecord if needed."""
        record = self.user_svc.upsert_user(username)
        return record.user_id

    def _set_auth_cookie(self, user_id: int, response: WerkzeugResponse) -> None:
        response.set_cookie(
            self.cookie_settings.name,
            self.token_signer.sign_user_id(user_id),
            httponly=self.cookie_settings.httponly,
            secure=self.cookie_settings.secure,
            samesite=self.cookie_settings.samesite,
            max_age=self.cookie_settings.max_age,
            path="/",
        )

    # ------------------------------------------------------------------
    # Logout
    # ------------------------------------------------------------------

    def logout(
        self,
        session_uid: int | None,
        cookie_value: str | None,
        index_url: str,
    ) -> LogoutResult:
        """Clear session, delete stored token, clear auth cookie."""
        user_id = session_uid

        session.pop("uid", None)
        session.pop(self.request_token_key, None)
        session.pop(self.request_secret_key, None)
        session.pop(self.oauth_state_nonce, None)
        session.pop("username", None)

        logger.info("Logout requested, user_id: %s", user_id)

        # extract user_id from signed cookie if needed
        if user_id is None and cookie_value:
            user_id = self.token_signer.extract_user_id(cookie_value)
            logger.debug("Extracted user_id from cookie: %s", user_id)

        response = make_response(redirect(index_url))
        response.delete_cookie(self.cookie_settings.name, path="/")
        g._current_user = None

        # delete user token if possible
        if isinstance(user_id, int):
            try:
                self.token_manager.delete_token(user_id)
                logger.info("User token deleted for user_id: %s", user_id)
                return LogoutResult(
                    success=True,
                    response=response,
                    messages=[("You have been logged out successfully.", "success")],
                )
            except Exception:
                logger.exception("Failed to delete user token during logout")
                return LogoutResult(
                    success=False,
                    response=response,
                    messages=[("Error while clearing OAuth credentials.", "danger")],
                )
        return LogoutResult(
            success=True,
            response=response,
            messages=[("Session cleared.", "success")],
        )


__all__ = [
    "AuthFlowService",
]
