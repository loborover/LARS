"""movement tracking: container types, handling units, movement events, location floor

Revision ID: 202612120000
Revises: c71b4a027400
Create Date: 2026-12-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '202612120000'
down_revision: Union[str, Sequence[str], None] = 'c71b4a027400'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 위치: 층 + 평면 좌표(x, y). 도면 객체 id(layout_ref)는 선택 항목
    op.add_column('factory_locations', sa.Column('floor', sa.String(), nullable=True))
    op.add_column('factory_locations', sa.Column('layout_ref', sa.String(), nullable=True))
    op.create_index('ix_factory_locations_floor', 'factory_locations', ['floor'])

    op.create_table(
        'container_types',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('capacity', sa.Float(), nullable=True),
        sa.Column('capacity_unit', sa.String(), nullable=True),
        sa.Column('rules', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_container_types_code', 'container_types', ['code'], unique=True)
    op.create_index('ix_container_types_category', 'container_types', ['category'])

    op.create_table(
        'handling_units',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(), nullable=False),
        sa.Column('container_type_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='stored'),
        sa.Column('current_location_id', sa.Integer(), nullable=True),
        sa.Column('contents', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('attributes', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['container_type_id'], ['container_types.id']),
        sa.ForeignKeyConstraint(['current_location_id'], ['factory_locations.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_handling_units_code', 'handling_units', ['code'], unique=True)
    op.create_index('ix_handling_units_container_type_id', 'handling_units', ['container_type_id'])
    op.create_index('ix_handling_units_status', 'handling_units', ['status'])
    op.create_index('ix_handling_units_current_location_id', 'handling_units', ['current_location_id'])

    op.create_table(
        'movement_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('handling_unit_id', sa.Integer(), nullable=False),
        sa.Column('from_location_id', sa.Integer(), nullable=True),
        sa.Column('to_location_id', sa.Integer(), nullable=False),
        sa.Column('departed_at', sa.DateTime(), nullable=False),
        sa.Column('arrived_at', sa.DateTime(), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='in_transit'),
        sa.Column('carrier', sa.String(), nullable=True),
        sa.Column('worker', sa.String(), nullable=True),
        sa.Column('contents', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('source', sa.String(), nullable=False, server_default='manual'),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('recorded_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['handling_unit_id'], ['handling_units.id']),
        sa.ForeignKeyConstraint(['from_location_id'], ['factory_locations.id']),
        sa.ForeignKeyConstraint(['to_location_id'], ['factory_locations.id']),
        sa.ForeignKeyConstraint(['recorded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    for col in ('handling_unit_id', 'from_location_id', 'to_location_id', 'departed_at', 'arrived_at', 'status'):
        op.create_index(f'ix_movement_events_{col}', 'movement_events', [col])


def downgrade() -> None:
    op.drop_table('movement_events')
    op.drop_table('handling_units')
    op.drop_table('container_types')
    op.drop_index('ix_factory_locations_floor', table_name='factory_locations')
    op.drop_column('factory_locations', 'layout_ref')
    op.drop_column('factory_locations', 'floor')
