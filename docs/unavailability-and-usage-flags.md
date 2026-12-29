# Unavailability & Usage Flags

## Motivation
The language ecosystems have various concepts around unpublishing or marking things  (yanking, unpublishing, deprecation, archival, ...) with different meanings at different levels (Package vs. Release vs. Artifact).

## Design / Implementation
We break this down to two states at Package and at Artifact level:
- `unavailable: bool`
    - Meaning: not served anymore
    - `Package.unavailable` = Registry serves no artifacts for this package
    - `Artifact.unavailable` = Artifact is not served by the API anymore
- `usage_flag: str | None`
    - Meaning: served, but flagged with a warning (e.g. deprecation, archival)
    - `Package.usage_flag` = Registry serves the package with this warning at package level (e.g. PyPI deprecation and project status)
    - `Artifact.usage_flag` = Registry marks the artifact with this warning (e.g. npm deprecation, PyPI yanking)

Unavailability is propagated from the package to its artifacts as well as upwards in the case of a package where all artifacts are unavailable. Usage flags are not propagated, but the model offers hybrid properties:
- Package.has_unflagged_artifact is true if the package is unflagged and has at least one available, unflagged artifact.
- Artifact.is_flagged is true if the artifact or the package is flagged.

## Ecosystem Details
### npm
- "Unpublishing" ([Docs](https://docs.npmjs.com/unpublishing-packages-from-the-registry))
    - Affects `Package.unavailable` and `Artifact.unavailable`
- "Deprecation" ([Docs](https://docs.npmjs.com/deprecating-and-undeprecating-packages-or-package-versions))
    - Affects `Artifact.usage_flag`

### RubyGems
- "Yanking" ([Issue](https://github.com/ruby/rubygems/issues/858), [Blog](https://blog.rubygems.org/2015/04/13/permadelete-on-yank.html))
    - Affects `Package.unavailable` and `Artifact.unavailable`

### PyPI
- "Deletion"
    - Affects `Package.unavailable` and `Artifact.unavailable`
- "Yanking" ([Docs](https://docs.pypi.org/project-management/yanking/))
    - Affects `Artifact.usage_flag`
- Lifecycle / status markers ([Docs](https://docs.pypi.org/project-management/archiving-projects/), [Issue](https://github.com/pypi/warehouse/issues/16844))
    - Archival / ... affects `Package.usage_flag`
    - Quarantine affects `Package.usage_flag` as well as `Package.unavailable` and `Artifact.unavailable`