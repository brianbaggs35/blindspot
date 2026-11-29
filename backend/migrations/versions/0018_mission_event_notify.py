"""Tell listeners when a mission event is written, so Mission Control can follow a mission live.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The notification is sent when the transaction commits, and carries only the ids (a
    # notification holds at most 8,000 bytes); the listener reads the row.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION notify_mission_event() RETURNS trigger AS $$
        BEGIN
            PERFORM pg_notify(
                'mission_event',
                json_build_object('id', NEW.id, 'mission_id', NEW.mission_id)::text
            );
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql
        """
    )
    op.execute("DROP TRIGGER IF EXISTS mission_event_notify ON mission_event")
    op.execute(
        "CREATE TRIGGER mission_event_notify AFTER INSERT ON mission_event "
        "FOR EACH ROW EXECUTE FUNCTION notify_mission_event()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS mission_event_notify ON mission_event")
    op.execute("DROP FUNCTION IF EXISTS notify_mission_event()")
