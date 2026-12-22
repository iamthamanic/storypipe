# Offline frame sequence

Run python -m storypipe.cel.sequence plan.json fresh-output cache. Paths relative to plan. Example plan for two actors or an actor and a prop

```json
{"style":"style.json","frames":[{"plates":"plates.json","view":0,"items":[
{"id":"actor","foot":[0,0,0],"height":1700,"views":{"front":"actor.png"},"anchors":{"hand":[200,800,0]}},
{"id":"bottle","foot":[200,700,0],"height":200,"views":{"front":"bottle.png"},"anchors":{"grip":[0,100,0]}}
],"contacts":[{"a":["actor","hand"],"b":["bottle","grip"],"mm":2}]}]}
```

Append frames with changed marks, views or Three.js captures for moving geometry. Supply tight transparent upright sprites, bottom center at foot, world mm, optional facing degrees. Anchors are world-axis offsets per frame. Missing drawings or failed anchor checks stop rendering. Backgrounds cached per capture, style and view. Clear cache after renderer upgrades. Only use trusted local inputs. Actor overlaps use foot depth ordering, room occlusion uses per-pixel rays. No mesh IK or automatic collision resolution. Output is a preview PNG sequence with view manifest, no audio or approval changes.

To carry the bottle, replace its foot with "attach":["actor","hand","grip"]. List the actor first. Update the hand offset with each pose. On release restore an explicit foot. Attachments translate without rotating sprites.
