# Disk-cache metadata allowance — 26 Dec 2026

This note records a production-log finding. It is not a promoted change.

On Step 48 the engine logged:

```
disk_capacity_bytes=17179869184
disk_metadata_allowance_bytes=33554432
```

`DiskMetadataAllowance(budget) = max(budget/32, 16 MiB)` is applied to
the ~1 GiB RAM prompt-cache budget, not to the 16 GiB disk budget.
32 MiB holds about 90–100 checkpoints. A 76k-token checkpoint costs
about 0.33–0.45 MB of metadata.

On the measured day the log showed 926 `disk_entry_evicted` events
against 81 `disk_restore` events. Median evicted entry: 76 212 tokens.
81% had `superseded=0 reused=0`. Retained payload was about 9–10 GiB of
the 16 GiB budget.

Raising `--cache-disk-bytes` to 24 or 32 GiB does not buy retention
while the metadata allowance stays at 32 MiB. The isolated 96 MiB
candidate in Step 83 did not fill that cap, so it did not measure the
production eviction path.

Expert cache stays 80 GiB. Wide prefill stays 8192 until a later window
shows MemAvailable staying at or above 9 GiB during the wide map.
