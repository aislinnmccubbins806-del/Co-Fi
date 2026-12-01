# Share draft preservation and review

Staging another completed or live share previously replaced the current draft without an explicit decision. A staged share must now be sent or discarded before another can be staged. `/share-review` redisplays its frozen contents only in the intended target session; reviewing never sends it.

Terminal tests cover overwrite rejection, wrong-target review and send rejection, and delivery of the original reviewed text. The hub integration suite passed, and the installed OpenCode executable passed completed and partial reviewed sharing through the Rust bridge using a local model simulator. No authenticated service was contacted.
