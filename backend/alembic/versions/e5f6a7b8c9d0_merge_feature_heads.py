"""merge feature migration heads into one

Revision ID: e5f6a7b8c9d0
Revises: 7900043d10a1, 7ea2a7af84a6, 9f3c1a7b2d4e, a1f9c2d4e6b7,
         f1a2b3c4d5e6, cc30141910fa

Parallel feature agents each branched their migration from
85e88a1a1c71 (quality intelligence), leaving six heads:
bulk import/QR (7900043d10a1), gauge calibration (7ea2a7af84a6),
golden samples (9f3c1a7b2d4e), change-trigger FPA (a1f9c2d4e6b7),
i18n/voice (f1a2b3c4d5e6) and dashboard covering indexes
(cc30141910fa). This merge revision joins them; it changes no schema.
"""
revision = 'e5f6a7b8c9d0'
down_revision = ('7900043d10a1', '7ea2a7af84a6', '9f3c1a7b2d4e',
                 'a1f9c2d4e6b7', 'f1a2b3c4d5e6', 'cc30141910fa')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
