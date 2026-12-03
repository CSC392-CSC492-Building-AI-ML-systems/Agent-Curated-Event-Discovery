from sqlalchemy import UUID, Column, DateTime, Table, MetaData, Text

# Read-only table representing user auth info
metadata = MetaData(schema="auth")
auth_users = Table(
    "users",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("email", Text),
    Column("last_sign_in_at", DateTime(timezone=True)),
)