# Guard workspace directory chain during launch

The approved command now carries its canonical workspace to the private worker. The worker opens and checks the workspace and each directory down to the approved working directory, holding them without delete sharing until process creation returns. It rejects inaccessible, redirected or excessively deep paths before launching. This requires read access on the guarded directories and does not secure ancestors above the workspace, later changes, or the process's operating-system access.

Windows tests confirmed the workspace and an intermediate directory cannot be renamed while guarded, and that substituting an intermediate junction to an outside location after approval prevents the command from starting. All seven real runner tests passed. The rebuilt backend also passed the hub direct-command test and all 16 ACP terminal integration tests.
