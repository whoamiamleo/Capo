"""Shared paging bound.

The largest offset any list accepts. Past it there is nothing to page to, and an
unbounded integer would overflow the database driver and come back as a 500.
"""

MAX_OFFSET = 2_147_483_647
