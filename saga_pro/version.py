"""App version: MAJOR.MINOR (the MINOR goes up with each release, the MAJOR with a big change).

Releasing: bump this, add a matching "## [x.y] - date" section to CHANGELOG.md, commit,
then tag the commit "vx.y" and push the tag. The Release workflow checks that the tag,
this number and the changelog agree, runs the tests and publishes the GitHub release.
"""

__version__ = "2.2"
