# Unknown terminal outcome during release

The ACP terminal bridge previously accepted any `finished` runner state for release, even when the reported outcome was unknown or missing. That could acknowledge cleanup without a confirmed outcome. Release now checks for an observed exit, cancellation, timeout or definite failed start before freeing the terminal; unknown and malformed outcomes fail the operation. The coordinator fails the affected session rather than returning a successful release.

Bridge tests cover malformed and unknown outcomes, a known failed start and a natural exit racing cancellation. A coordinator fixture checks the fatal path and lack of a success reply. Real-provider behavior and wider cleanup verification remain open.
