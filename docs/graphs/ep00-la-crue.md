# Branch graph: La crue (ep00-la-crue)

```mermaid
flowchart TD
    n_intro["intro"]
    n_path{"path"}
    n_bridge["bridge"]
    n_willows["willows"]
    n_lock["lock"]
    n_bastien(["bastien: talk with BASTIEN"])
    n_end_success["end-success"]
    n_end_partial["end-partial"]
    n_end_failure["end-failure"]
    n_END(("END"))
    n_intro --> n_path
    n_path -->|"Le vieux pont de bois"| n_bridge
    n_path -->|"Le chemin des saules"| n_willows
    n_bridge --> n_lock
    n_willows --> n_lock
    n_lock --> n_bastien
    n_bastien -->|"success"| n_end_success
    n_bastien -->|"partial"| n_end_partial
    n_bastien -->|"failure"| n_end_failure
    n_end_success --> n_END
    n_end_partial --> n_END
    n_end_failure --> n_END
    classDef start stroke-width:3px
    class n_intro start
```
