# `#2162` window reconstruction — 28 Dec 2026

Read-only. No new capture. Host paths, process IDs, and raw window logs
are omitted.

The first `#2162` window compared a healthy reference arm with a later
arm taken after the disk changed state. The same Step 48 binary then
read the 64k prefill at **860.7 tok/s**, matching the degraded signature
of the earlier windows. Against that later reference, the candidate is
**+0.51% to +3.76%** on 7 of 8 cells.

The window stays unreadable as a promotion result. `#2162` is not
rejected by that window.
