from alembic import context

from buddy.store import engine

with engine.begin() as conn:
    context.configure(connection=conn)
    context.run_migrations()
