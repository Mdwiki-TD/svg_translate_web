"""
Generic CRUD service/repository for Flask-SQLAlchemy models.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any, TypeVar

from flask_sqlalchemy import session
from sqlalchemy import Select, func, inspect, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, scoped_session

from ..base import BaseModel
from ..exceptions import RecordNotFoundError

logger = logging.getLogger(__name__)

SESSION_VAR = Session | scoped_session[session.Session]

PKT = TypeVar("PKT")  # primary key type, e.g. int, str, uuid.UUID


class CRUDService[ModelT: BaseModel]:
    """
    Generic CRUD service wrapping a single SQLAlchemy model.

    The model class is resolved automatically from the generic argument
    of the subclass, e.g. ``class AdminDbService(CRUDService[AdminUserRecord, int])``.
    """

    model: type[ModelT]

    def __init__(self, session: SESSION_VAR) -> None:
        self.session = session

        if getattr(self, "model", None) is None:
            raise ValueError("CRUDService requires a model class")

        self.model_name = getattr(self.model, "__name__", None)

    # ------------------------------------------------------------------ #
    # Read
    # ------------------------------------------------------------------ #

    def get_record_by_id(self, pk: PKT) -> ModelT | None:  # pyright: ignore[reportInvalidTypeVarUse]
        """Fetch a single row by primary key, or None if it doesn't exist."""
        try:
            return self.session.get(self.model, pk)
        except Exception as exc:
            # Roll back so a failed read (e.g. "MySQL server has gone away") does not
            # leave the session in a PendingRollbackError state for the next call.
            self._rollback_quietly()
            logger.error("Error getting %s id=%s: %s", self.model_name, pk, exc)
            return None

    def get_by(self, **filters: Any) -> ModelT | None:
        """Fetch a single row matching the given column=value filters."""
        try:
            stmt = select(self.model).filter_by(**filters)
            return self.session.execute(stmt).scalars().first()  # pyright: ignore[reportReturnType]
        except Exception as exc:
            self._rollback_quietly()
            logger.error("Error getting %s by filters: %s", self.model_name, exc)
            return None

    def list_items(
        self,
        *,
        filters: dict[str, Any] | None = None,
        order_by: Iterable[Any] | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[ModelT]:
        """
        Fetch multiple rows.

        `filters` is a simple column=value equality mapping. For anything
        more complex (OR, LIKE, joins, etc.), build your own `Select` and
        pass it to `list_by_statement` instead.
        """
        # Build a SQLAlchemy 2.0 select statement with optional filters, ordering, and pagination
        stmt = select(self.model)

        if filters:
            stmt = stmt.filter_by(**filters)

        if order_by:
            stmt = stmt.order_by(*order_by)

        if limit is not None:
            stmt = stmt.limit(limit)

        if offset is not None:
            stmt = stmt.offset(offset)

        result = self.session.execute(stmt).scalars().all()
        return list(result)  # pyright: ignore[reportReturnType]

    def list_by_statement(self, stmt: Select[tuple[ModelT]] | Select[ModelT]) -> Sequence[ModelT]:
        """Escape hatch: run a caller-built Select and return scalar results."""
        return self.session.execute(stmt).scalars().all()  # pyright: ignore[reportReturnType]

    def count(self, filters: dict[str, Any] | None = None) -> int:
        stmt = select(func.count()).select_from(self.model)
        if filters:
            stmt = stmt.filter_by(**filters)
        return self.session.execute(stmt).scalar_one()

    def exists(self, **filters: Any) -> bool:
        stmt = select(self._base_select().filter_by(**filters).exists())
        return bool(self.session.execute(stmt).scalar())

    # ------------------------------------------------------------------ #
    # Write
    # ------------------------------------------------------------------ #

    def add_record(self, instance: ModelT) -> ModelT:
        """Instantiate the model with `fields` and persist it."""
        try:
            self.session.add(instance)
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

        try:
            self.commit_or_rollback()
            self.session.refresh(instance)
            return instance
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

    def create(self, **fields: Any) -> ModelT:
        """Instantiate the model with `fields` and persist it."""
        try:
            instance = self.model(**fields)
            self.session.add(instance)
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

        try:
            self.commit_or_rollback()
            self.session.refresh(instance)
            return instance

        except (IntegrityError, Exception):
            logger.error("Error adding %s", self.model_name)
            raise

    def update(self, instance: ModelT, **fields: Any) -> ModelT:
        """Set attributes on `instance` and persist the change."""
        for key, value in fields.items():
            if not hasattr(instance, key):
                logger.warning("%s has no attribute %r; ignoring", self.model_name, key)
                # raise CRUDError(f"{self.model_name} has no attribute '{key}'")
                continue
            if value is not None:
                setattr(instance, key, value)

        self.commit_or_rollback()
        self.session.refresh(instance)

        return instance

    def update_by_id(
        self,
        pk: PKT,  # pyright: ignore[reportInvalidTypeVarUse]
        data: dict[str, Any],
        validate: bool = False,
    ) -> ModelT:
        """Set attributes on `instance` and persist the change."""
        record = self.get_record_by_id(pk)
        if record is None:
            logger.error("Error updating %s id=%s: record not found", self.model_name, pk)
            raise RecordNotFoundError(f"{self.model_name} with id={pk!r} not found")

        try:
            # if validate and hasattr(record, "validate"): record.validate()
            self.update(record, **data)
            return record
        except Exception as exc:
            self.session.rollback()
            logger.error("Error updating %s id=%s: %s", self.model_name, pk, exc)
            raise

    def upsert(self, pk: PKT, **fields: Any) -> tuple[ModelT, bool]:  # pyright: ignore[reportInvalidTypeVarUse]
        """
        Update the row with primary key `pk` if it exists, else create it.
        Returns (instance, created).
        """
        instance = self.get_record_by_id(pk)
        if instance is not None:
            return self.update(instance, **fields), False
        return self.create(**fields), True

    def upsert_by(self, keys: dict[str, Any], **fields: Any) -> tuple[ModelT, bool]:
        """
        Update the row matching `keys` if it exists, else create it.

        `keys` defines the *lookup identity* — the columns used to determine whether a matching row already exists
        (e.g. email or external_id). `fields` are the remaining values to update/create with.

        Important notes:
        - `keys` must not be empty. An empty dict would make get_by() run with no filters at all, potentially
          returning an arbitrary first row from the table.
        - `keys` and `fields` must not overlap on column names. This guarantees the "lookup identity" and "created
          identity" are always the same. Without this check, the lookup could search using one value (e.g. an old
          email) while the newly created row ends up with a different value (e.g. a new email) for that same column.
        - There is a potential race condition between the lookup step (get_by) and the insert step (create): two
          concurrent calls could both see "no row exists" and both attempt to create one, causing one of them to
          fail with a unique-constraint IntegrityError. We catch that and retry as an update instead of failing
          outright.
        - This approach relies on an actual unique constraint in the database on the `keys` columns. Without one,
          IntegrityError will never be raised, and nothing will actually prevent duplicate concurrent inserts.

        Args:
            keys: Lookup identity columns; must not be empty.
            **fields: Remaining fields to update on an existing row, or to add (merged with keys) when creating a
                new one.

        Returns:
            tuple: (instance, created) where created=True if a new row was created, or False if an existing row was
            updated.

        Raises:
            ValueError: If `keys` is empty, or if `keys` and `fields` overlap.
            IntegrityError: If creation fails for a reason other than the expected key race (e.g. a different
                unique constraint), and the retry lookup also fails to find the row.
        """
        # 1) Reject empty keys: without this, get_by() would search with no filters at all, potentially returning
        #    an arbitrary first row from the table instead of a real match.
        if not keys:
            raise ValueError("upsert_by requires at least one non-empty key")

        # 2) Reject overlapping column names between keys and fields, to prevent the lookup identity from
        #    diverging from the created identity (see the "Important notes" section in the docstring above).
        overlap = set(keys) & set(fields)
        if overlap:
            raise ValueError(f"upsert_by: keys and fields overlap: {overlap}")

        # 3) Try to find an existing row using keys only. `fields` is intentionally excluded from the lookup so
        #    that the search identity can never be influenced by the values we intend to write.
        instance = self.get_by(**keys)
        if instance is not None:
            # Row exists -> update fields only (keys are left untouched, since they define identity).
            return self.update(instance, **fields), False

        # 4) No matching row found (as far as we could see) -> attempt to create one. `keys` is merged with
        #    `fields` so the new row's identity columns are populated alongside the rest of its data.
        data = {**keys, **fields}
        try:
            return self.create(**data), True
        except IntegrityError:
            # Most likely a race: a concurrent request created the same row between our get_by() call above and
            # this create() call. Roll back the failed transaction, then re-fetch and update instead of creating.
            self.session.rollback()
            instance = self.get_by(**keys)
            if instance is not None:
                return self.update(instance, **fields), False
            # The row still doesn't exist, so the error came from something else (e.g. a different unique
            # constraint on `fields`) -> re-raise the original error rather than masking it.
            raise

    def delete_by_id(self, pk: PKT) -> bool:  # pyright: ignore[reportInvalidTypeVarUse]
        """Delete a record by primary key.

        Args:
            pk: Primary key value for the configured model.

        Returns:
            True when a row was deleted, otherwise False.
        """
        if pk is None:
            return False

        record = self.get_record_by_id(pk)
        if record:
            return self.delete_record(record)
        return False

    def delete_record(self, record: ModelT) -> bool:
        try:
            self.session.delete(record)
            self.commit_or_rollback()
            return True
        except Exception as e:
            self._rollback_quietly()
            logger.error("Error deleting %s %s", self.model_name, e)
            return False

    # ------------------------------------------------------------------ #
    # bulk insert/update
    # ------------------------------------------------------------------ #

    def bulk_create(self, items: Iterable[dict[str, Any]]) -> Sequence[ModelT]:
        try:
            instances = [self.model(**fields) for fields in items]
            self.session.add_all(instances)
            self.commit_or_rollback()
        except Exception as exc:
            logger.error("Error bulk creating %s: %s", self.model_name, exc)
            # Rollback to clear any invalid transaction state so the session
            # can recover on the next call.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise
        return instances

    def bulk_update(self, items: Iterable[dict[str, Any]], *, commit: bool = True) -> int:
        """Update many rows by primary key in a single executemany call.

        Each item must contain the primary key attribute(s) of the model plus the
        columns to change, e.g. ``[{"id": 1, "status": "done"}, {"id": 2, "status": "failed"}]``.
        Items may update different columns; they are grouped by SQLAlchemy.

        Args:
            items: Mappings of primary key + new values.
            commit: Commit after the update. Pass False to let the caller control the transaction.

        Returns:
            The number of items submitted for update.

        Raises:
            ValueError: If an item is missing a primary key attribute or has nothing to update.
        """
        rows = list(items)
        if not rows:
            return 0

        mapper = inspect(self.model)
        pk_names = [mapper.get_property_by_column(col).key for col in mapper.primary_key]  # pyright: ignore[reportOptionalMemberAccess]

        for row in rows:
            missing = [name for name in pk_names if name not in row]
            if missing:
                raise ValueError(f"bulk_update: item is missing primary key field(s) {missing}: {row}")

            if len(row) == len(pk_names):
                raise ValueError(f"bulk_update: item has no fields to update: {row}")

        try:
            # ORM bulk UPDATE by primary key (SQLAlchemy 2.0)
            self.session.execute(update(self.model), rows)
            if commit:
                self.commit_or_rollback()
        except Exception as exc:
            logger.error("Error bulk updating %s: %s", self.model_name, exc)
            # Rollback to clear any invalid transaction state (e.g. after a
            # lost connection) so the session can recover on the next call.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise

        return len(rows)

    # ------------------------------------------------------------------ #
    # or 404
    # ------------------------------------------------------------------ #

    def get_or_404(self, pk: PKT, description: str | None = None) -> ModelT:  # pyright: ignore[reportInvalidTypeVarUse]
        """Fetch a single row by primary key, or raise a 404."""
        instance = self.get_record_by_id(pk)
        if instance is None:
            raise RecordNotFoundError(description or f"{self.model_name} with id={pk!r} not found")

        return instance

    def update_or_404(self, pk: PKT, **kwargs) -> ModelT:  # pyright: ignore[reportInvalidTypeVarUse]
        """Update an assessment record."""
        orm_obj = self.get_record_by_id(pk)
        if not orm_obj:
            raise RecordNotFoundError(f"Record with ID {pk} not found")

        if not kwargs:
            return orm_obj

        return self.update(orm_obj, **kwargs)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def commit_or_rollback(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _base_select(self) -> Select[tuple[ModelT]]:
        return select(self.model)  # pyright: ignore[reportReturnType]

    def expire_all(self) -> None:
        self.session.expire_all()

    @staticmethod
    def validate_or_raise(_match_empty: bool = True, **kwargs) -> None:
        for x, v in kwargs.items():
            # (if not v) will catch (None, 0, [], {}, etc.)
            if (_match_empty and not v) or v is None:
                raise ValueError(f"{x.capitalize()} is required")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def dialect_name(self):
        return self.session.get_bind().dialect.name

    def _is_sqlite(self) -> bool:
        return self.session.get_bind().dialect.name == "sqlite"

    def _year_sql(self, column: str) -> str:
        """
        Return a raw SQL fragment that extracts the year of ``column``.

        Raw SQL passed to ``text()`` cannot use ``YEAR()`` on SQLite, so the
        fragment is chosen according to the active engine.
        """
        if self._is_sqlite():
            return f"CAST(strftime('%Y', {column}) AS INTEGER)"
        return f"YEAR({column})"

    def release_db_connection(self) -> None:
        """End the read transaction left open by the initial loads.

        The loads above leave the session in a transaction that keeps its connection
        checked out. Fetching the first changed title can take minutes, during which
        that connection sits idle and the server drops it ("MySQL server has gone away").
        ``pool_pre_ping`` / ``pool_recycle`` only apply when a connection is taken from the
        pool, so they cannot help a connection that never went back. Committing returns it,
        and the next ``persist`` checks out a fresh, validated one.
        """
        try:
            self.commit_or_rollback()
        except Exception as e:
            logger.warning("Failed to release DB connection: %s", e)

    def _rollback_quietly(self) -> None:
        """Roll back the session, swallowing errors so the original exception is not masked."""
        try:
            self.session.rollback()
        except Exception as exc:
            logger.warning("Rollback failed for %s: %s", self.model_name, exc)

    def _run_read(self, fn):
        """Run a read; on a dropped connection, roll back and retry once."""
        try:
            return fn()
        except DBAPIError as exc:
            self._rollback_quietly()
            if not exc.connection_invalidated:
                raise
            logger.warning("Connection dropped for %s, retrying once: %s", self.model_name, exc)
            return fn()

    @staticmethod
    def _utc_now(replace_tzinfo: bool = True) -> datetime:
        """Naive UTC now, comparable with the DB's naive timestamps."""
        now = datetime.now(UTC)
        if replace_tzinfo:
            now = now.replace(tzinfo=None)
        return now


__all__ = [
    "CRUDService",
]
