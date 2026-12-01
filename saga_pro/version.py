"""App version (semantic versioning: MAJOR.MINOR.PATCH).

Releasing: bump this, add a matching "## [x.y.z] - date" section to CHANGELOG.md, commit,
then tag the commit "vx.y.z" and push the tag. The Release workflow checks that the tag,
this number and the changelog agree, runs the tests and publishes the GitHub release.
"""

__version__ = "1.3.0"
