# Static support candidates

Run `python -m storypipe.contacts3d views/scene.json library/models3d checks` after models3d render. Use a fresh output folder and Blender on PATH. The trusted input is the original room/1 scene and its cameras. The command rechecks model revisions, placement and image hashes. A digest is not a signature.

Optional --profiles FILE accepts {"seat":[300,260,800],"place":[100,100,200]} in millimetres (world width X, depth Z, clearance Y). These are test defaults, not anatomical dimensions. Only chairs and tables qualify. The point is the transformed GLB surface, not the top of its bounding box. A 9 by 9 grid samples the footprint on the same instance within 1 mm and upward normal >= 0.96. Vertical rays check free space above the surface with 1 mm tolerance. Any unsupported, uneven or obstructed sample blocks the candidate.

contacts.json records the inputs, revisions, point, counts and per-camera visibility of the centre from orthographic first hits within 2 mm. Pixel origin is top left. PNG overlays mark visible centres only. Hidden centres remain physically testable. This is a sampled static review, not continuous collision detection. Thin geometry can be missed. No pose, grasp, animation, automatic approval or episode mutation follows.
