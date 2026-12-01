# Custom game and local CLI regression

Ran the seven custom-engine tests after the recent CLI work. They passed the five-route automated playability check, character selection, double-jump limit, save validation, explicit provider-launch argument handling and the Workbench's real local CLI initialize/sweep/accept flow in a temporary workspace. The Workbench test verifies it does not create project-local state in that workspace.

These checks use the custom Python/Tkinter engine and do not establish human playability, an end-to-end clean-machine install, authenticated agent behavior or a tmux session.

Follow-up: the Agent Deck now has an explicit Windows **Open Cof-Ai Hub** button alongside the existing direct provider launches. It requests a new console for the same workspace, does not pass the optional direct-launch prompt, and reports launch as requested rather than claiming provider readiness. Button-focused key events do not trigger the deck's direct-launch shortcut. The custom-engine suite passed eight tests and the hub terminal suite passed 98. The subprocess launch was inspected with a mock; a real game-to-hub console launch has not yet been verified.

November 4 handoff check: invoked the actual Agent Deck button with the Tk window hidden and the real hub subprocess attached to an existing Windows pseudo-terminal. The hub opened with the temporary workspace selected, `/workspace` showed that path, and `/quit` returned exit code 0. The test replaced the new-console creation flag so the agent could interact with the inherited terminal; it therefore does not verify creation or display of the separate console used by the real button. No provider was started and no model prompt was sent.
