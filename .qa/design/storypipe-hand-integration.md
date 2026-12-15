# Design & verbindlicher Arbeitsvertrag: StoryPipe Hand/Prop Integration

Stand der Quellen: 13.12.2026. Ziel: einen einzigen implementierbaren Auftrag fuer GrokBuild und einen unabhängigen Abnahmevertrag fuer GrokBot. Keine Produktionscode-Aenderung durch dieses Dokument.

## Problem & Intent

Die bisherige Handdemo hat zwei aktive Renderpfade, zeichnet sichtbare geometrische Primitive statt einer durchgehend geskinnten Hand, rendert mit Three.js nur Keyframes und kann einen alten SVG-Fallback als gueltiges Ergebnis behandeln. Sie hat einen erfolgreichen technischen CI-Lauf, aber die externe visuelle Abnahme PH-REV-20261212-1348 nicht bestanden. Ziel ist eine wiederverwendbare, anatomisch und stilistisch abgenommene Hand- und Prop-Interaktion im bestehenden StoryPipe-Vertrag: GrokBot authored Aktionen und Referenzassets; StoryPipe plant und rendert deterministisch. Nicht erneut eine eigenstaendige Demo-App bauen.

## Non-Goals

- Kein Studio, kein neuer Editor, keine Cloud, kein neuer MCP, keine KI zur Laufzeit.
- Keine konkurrierenden Rigs, Grip Solver, Timelines oder Produktionsrenderer. Keine ganze Neuimplementierung bestehender StoryPipe-Funktionen.
- Keine sichtbaren Kapseln, Quader, Kugeln oder Zylinder als Handoberflaeche. Unsichtbare Collider und Debug-Overlays sind davon ausgenommen. Props duerfen parametrisch aus Primitiven bestehen.
- Keine Codeuebernahme aus Procedural Arm Rig ohne explizite Lizenz/Erlaubnis. Keine stillen Fallbacks, keine Eigenfreigabe als externe Abnahme. Bestehende SVG-Serienassets und immutable Runs bleiben erhalten.
- Kein Main-Merge, kein Tag/PyPI-Release, keine Aktivierung in der regulären Produktion vor den vereinbarten Freigaben.

## Assumptions und verifizierte Ausgangslage

- StoryPipe PR #1: https://github.com/iamthamanic/storypipe/pull/1 ; HEAD 683a1ea593c4723a97f014264587f700801aee9f, Draft. Aktualisierten HEAD und lokale Aenderungen vor Implementierung pruefen, nicht blind resetten.
- Negativer Review: https://github.com/iamthamanic/storypipe/pull/1#issuecomment-7651981965 ; Serien-Review f7bea7895039e4eab0815824f5b1fe10a74a54d6, Zielbild PHR1348-05_zielreferenz_PHR-03.png dort verlinkt. 230 Tests sind Bericht des Builders, nicht unabhängige Ausfuehrung. GitHub CI war erfolgreich. Review-Dateien und konkrete private Assets muss der lokale Agent selbst laden.
- StoryPipe besitzt Python-CLI, eine Timeline, Rig-/Asset-Registry, bestehendes 2-Bone-IK, Prop-Verben, Raster- und SVG-Compositor, einen experimentellen Node/Three.js-Renderer. Shared Scene: rechtshaendig, Meter, +Y oben, +Z front, Projektionsfunktion.
- Handhold ist eine private-markierte MIT-Anwendung im npm-Sinn (kein nachgewiesenes publiziertes Library-Paket), nicht ein einzubettender Service. Node >=22.12; Three ^0.170.0, three-mesh-bvh ^0.8.3. StoryPipe experimentell: Node >=18, Three ^0.187.0. Versionskompatibilitaet nicht behaupten; Prozessgrenze ist fuer den ersten Schnitt sinnvoll.
- WebXR-Assets sind MIT, konkrete Dateien und Skin-Bindings vor Nutzung pruefen. Procedural Arm Rig ist oeffentlicher HTML/JS-Code, Three 0.160, echte SkinnedMesh-Referenz, keine Lizenzdatei nachgewiesen. Nur funktionale Referenz bis Erlaubnis.

## Options Considered

### A — Handhold authoring-time CLI + geriggtes GLB + bestehender Renderer (empfohlen)
- Handhold einmal pro Hand/Prop/Grip/Geometrie-Version ausfuehren. Ausgaben als validierte, versionierte Grip Assets verwenden. Renderer benutzt exakt dasselbe Handmesh und dieselbe Pose. StoryPipe besitzt Szenenzeit, Arm-IK, Objektbindung und Export. Bestehende render3d-Vertragslogik wiederverwenden, nicht blind den statischen Rasterimport fuer bewegte Layer.
- Pros: keine erneute Anatomie-/Greiferfindung; getrennte Node-/Three-Versionen fuer Import/Authoring und Rendering moeglich; keine zweite Produktionsengine. Cons: Konvertierung, Lizenz-/Runtime-/Kompatibilitaetstest und lokales Packaging notwendig; QA fuer hybride Koerper muss ergänzt werden.

### B — Handhold Kernmodule direkt integrieren
- Nach A nur bei belegtem Vorteil die kleinste lizenzierte, getestete Teilmenge in ein internes Node-Modul uebernehmen. Versionen/Quellcommit und MIT-Hinweise erhalten. Kein Handhold-Frontend, keine fremden Engine-Exporte als Produktionsschritt. Pros: kleinerer Runtime-Footprint nach erfolgreichem Port; Cons: API-/Versionspflege und mehr initiale Entwicklungsarbeit. Kein sofortiger Port auf Verdacht.

### C — YAGNI: Handhold nur zum Erstellen eines geprueften festen Griffs
- Falls generisches Authoring aktuell blockiert ist: einen validierten Flaschengriff als Asset exportieren und mit vorhandener StoryPipe-Animation benutzen, ohne Solver zur Laufzeit. Dies ist ein legitimer erster Slice, kein universeller Griffsolver und kein Final-PASS fuer generische Props. Keine neue Handgeometrie auf Verdacht bauen.

## Decision

Option A. Ein unveraenderter Upstream-Test vor jeder Implementierung. Nur eine Handpose-Autoritaet. Kein zweiter Solver: bisheriger Python-Grasp-PoC wird aus dem aktiven Handhold-Pfad entfernt bzw. auf reine notwendige Validierung reduziert; vorhandene generische IK-, Motion-, Transform- und Scene-Funktionen bleiben, soweit korrekt. Kein GPU-/ML-Modell erforderlich. Katulu zuerst; zweite kompatible Figur/Prop erst als Generalisierungsbeweis.

## Research — Quellvertrag statt Vermutungen

| Zweck | Gepinnte oder konkrete Quelle |
|---|---|
| StoryPipe Agentenregeln | https://github.com/iamthamanic/storypipe/blob/683a1ea/AGENTS.md |
| Ist-Architektur | https://github.com/iamthamanic/storypipe/blob/683a1ea/docs/reports/PROCEDURAL_HAND_ARCHITECTURE.md |
| Integrationsplan | https://github.com/iamthamanic/storypipe/blob/683a1ea/docs/reports/PROCEDURAL_HAND_INTEGRATION_PREP.md |
| Aktiver SVG-Pfad und falsche Videos | https://github.com/iamthamanic/storypipe/blob/683a1ea/src/storypipe/procedural/poc.py#L533-L554 |
| Three.js Aufruf: fail soft und keyframes | https://github.com/iamthamanic/storypipe/blob/683a1ea/src/storypipe/procedural/poc.py#L670-L686 |
| Handrenderer (Quader/Ellipsoid/Fingersegmente) | https://github.com/iamthamanic/storypipe/blob/683a1ea/experimental/procedural-hand-three/src/app.js#L72-L176 |
| Kamera folgt Hand/Flasche; Alpha deaktiviert | https://github.com/iamthamanic/storypipe/blob/683a1ea/experimental/procedural-hand-three/src/app.js#L245-L350 |
| Hardcodierter Flaschen-Export | https://github.com/iamthamanic/storypipe/blob/683a1ea/src/storypipe/procedural/three_export.py |
| Bestehender render3d Job-/Output-Vertrag und bewegter Pivot-Blocker | https://github.com/iamthamanic/storypipe/blob/683a1ea/src/storypipe/render3d.py#L116-L174 |
| Handhold Commit | https://github.com/Ozbrett/handhold/tree/270b74ee4d5c64f8e7d7ac19aea760115d3aba59 |
| Handhold CLI | https://github.com/Ozbrett/handhold/blob/270b74ee4d5c64f8e7d7ac19aea760115d3aba59/docs/command-line.md |
| Handhold Pose-Format v3 | https://github.com/Ozbrett/handhold/blob/270b74ee4d5c64f8e7d7ac19aea760115d3aba59/docs/pose-format.md |
| Handhold Motion-Format v1 | https://github.com/Ozbrett/handhold/blob/270b74ee4d5c64f8e7d7ac19aea760115d3aba59/docs/motion-check.md |
| Handhold QA / Grenzen | https://github.com/Ozbrett/handhold/blob/270b74ee4d5c64f8e7d7ac19aea760115d3aba59/docs/how-it-works.md |
| Handhold Lizenz | https://github.com/Ozbrett/handhold/blob/270b74ee4d5c64f8e7d7ac19aea760115d3aba59/LICENSE |
| WebXR Handassets | https://github.com/immersive-web/webxr-input-profiles/tree/f4992299601614adbfefd398dc8e281556bb7444/packages/assets/profiles/generic-hand |
| WebXR Assets Lizenz | https://github.com/immersive-web/webxr-input-profiles/blob/f4992299601614adbfefd398dc8e281556bb7444/packages/assets/LICENSE.md |
| Procedural Arm Rig Referenz (Lizenz ungeklärt) | https://github.com/apekshik/procedural-arm-rig |
| Three.js GLTFLoader/SkinnedMesh | https://threejs.org/docs/pages/GLTFLoader.html ; https://threejs.org/docs/pages/SkinnedMesh.html |

Recherchegrundlage: search-first, foundations (ein Besitzer je Entscheidung), documentation-lookup-Prinzip (tatsaechliche Quellvertraege), Ponytail (bestehende Schnittstellen vor Neubau). Lokale Ausfuehrung und konkrete Assets nicht hier getestet.

## Implementation Sketch — GrokBuild Auftrag (verbindlich)

### Gate 0 — Baseline einfrieren und Upstream tatsaechlich ausfuehren

1. Lies AGENTS.md, laufenden Draft PR #1, aktuellen Serien-Commit, PHR1348-05 und Review. Erfasse aktuellen lokalen Code/Versionen. Lege Acceptance und Fixture-Versionen vor dem Code an. Bestehende private Serienassets nicht in public repo aufnehmen. Nutze fest gepinnte Quellen, npm-Lockfiles, SHA256 fuer GLB/Props und Renderer. Keine stillen Downloads waehrend einer Produktion.
2. Checkout des angegebenen Handhold-Commits in einer isolierten lokalen Dependency-/Tools-Umgebung; npm ci soweit Lockfile vorhanden, Node >=22.12, dokumentierter Browser (Edge/Chrome laut Upstream). Upstream-Tests und unveraenderte Demo ausfuehren. Beispiel aus der tatsaechlichen CLI: `node scripts/handhold.mjs --hand sample-hand --object sample:ball --arm none --out <new-output> --unreviewed`. Das ist ein Entwicklungsprobe, keine Freigabe. Dann dasselbe mit importierter rechter/linksseitiger WebXR-Hand und massstabsgetreuer GLB-Flasche. Syntax `--hand <file> --object <file> --arm none --out <new-output> --unreviewed`; Grip-Position/Orientierung aus Asset, keine erfundenen Konstanten. Handhold-CLI erzeugt auch nicht benoetigte Engine-Exporte; fuer den Spike tolerieren, spaeter nur bei gemessenem Bedarf schlanker machen. Output pose.json/GLB/summary.png bzw. tatsaechliche Screenshot-Dateien/summary.json und Logs archivieren. `--unreviewed` erlaubt nur Entwickler-Artefakte, niemals READY/Release aus einem Exit-Code allein ableiten. Upstream `stable`/holds muss true sein, Problem-Liste leer; Bild muss einen brauchbaren Griff zeigen.
3. Pruefe WebXR-GLB auf Skinning, Bone-Namen, Bind Pose, handedness, Units, Gewichte, zusammenhaengende Handoberflaeche. Render neutrale offene Hand, Faust, Daumenopposition und Zeigegeste. PHR-03 ist kuenstlerische Referenz, nicht zwingend exakte physikalische Massvorgabe. WebXR ist Basis, nicht bereits Katulu-Design. Falls das Modell unpassend: begruendeter lizenzierter alternativer GLB oder qualifizierte Modellkorrektur; kein Rueckfall auf Primitiv-Hand. Nach Aenderung von Mesh/Weights/Proportionen Griff neu loesen und pruefen.
4. Zwei erfolglose gezielte Versuche desselben Blockers: BLOCKED, Logs/Minimalfall und naechste Entscheidung, nicht weiter blind bauen. Keine GrokBot-Uebergabe bei fehlgeschlagenem Upstream-/Mesh-Gate.

### Gate 1 — Vertrag und Dateigrenzen

Aenderungslandkarte (Namen neuer Hilfsfunktionen sind ZIELSIGNATUREN, keine vorgetaeuschte vorhandene API; lokale Konventionen bevorzugen):

| Datei/Modul | Verbindliche Aenderung |
|---|---|
| `src/storypipe/procedural/poc.py` | Einen Three.js-Testpfad behalten. `run_poc` CLI-Vertrag soweit kompatibel erhalten. SVG-Kapsel-Build/Encode und fail-soft/private alternative Renderer entfernen; bestehende historische Medien nur archiviert referenzieren. `_run_three_renderer` Fehler mit nonzero/StoryPipeError propagieren. `--frames all`, saubere Output-Dir, Timeout, Protokolle, vollstaendige Manifestpruefung vor Encode. Kein READY bei stale/fehlenden Frames. |
| `src/storypipe/procedural/grasp.py` | Handhold-Pose autoritativ verwenden, nicht zusaetzlich die alte Python-Zylinderpose ueber sie schreiben. Aktiven doppelten Solver entfernen; no-grip und Kontakt-/Bind-Validierung erhalten. Falls neue Authoring-Funktion sinnvoll: kleine gepinnte CLI-Bruecke `solve_grip(hand_asset, prop_asset, grip_spec) -> validated_grip` innerhalb procedural; keine HTTP/MCP-Schicht. |
| `src/storypipe/procedural/hand.py` | Vorhandene Joint-Limits/FK nur dort erhalten, wo noch benoetigt; keine Neu-Bindung der GLB-Hand aus origin/tip/radius. Pose im Model-Bone-System, explizite Bone-Map/Bind Pose. Charakter-Proportionen aus Assetprofil, keine Katulu-Hardcodes im generischen Pfad. |
| `src/storypipe/procedural/object.py` | Flasche als Daten-Fixture statt globalen zwingenden `KATULU_MEDICINE_BOTTLE` im generischen Renderer. Ein Prop-Asset beschreibt sichtbares Mesh, Collider (passend), Einheiten, Grip-Bereich, ID/Hash und lokale Transformation. Koordinaten- und SVG-Massstabsfehler korrigieren. |
| `src/storypipe/procedural/three_export.py` | Bestehendes Job-Format versioniert erweitern/ersetzen, nicht zwei konkurrierende Schemas langfristig. `export_clip_json` nutzt validierte Pose/Asset-IDs und tatsaechliche Timeline-/Testframes; pro Frame autoritative Hand-Welttransform/Bone-Pose und Prop-Transform. Keine fest verdrahtete Flasche im generischen Vertrag. |
| `experimental/procedural-hand-three/src/app.js` | Ersetze `buildPalmSurface`, `buildFinger`, `buildHand` als sichtbaren Primitivpfad. GLTFLoader laedt ein vorhandenes SkinnedMesh einmal pro Job; Bind/Skeleton erhalten; pro Frame nur Bone-/Welttransforms aktualisieren. Kein rebuild pro Frame. Style-Material, korrekte Silhouettenkontur ohne Innenkugel-Linien. Hand/Prop in einer WebGL-Szene. Kamera aus Job, nicht `gripLookAt(frame)`; transparentes RGBA fuer Komposition, stationaerer Tisch/Referenzebene fuer Test. |
| `experimental/procedural-hand-three/src/render.mjs` | Vollstaendige Sequenz, eindeutige frame IDs, manifest + SHA256 und Pose-Daten. Echte Browser-/Page-/Decode-Fehler als Fehler behandeln, keine PNGs aus alten Runs uebernehmen. Browser/Server im Fehlerfall schliessen. Explizite Frame-Rate vom Job, kein Keyframe-only in Abnahme. |
| `src/storypipe/procedural/motion.py` | Bestehende Phasen und ein stabiler Objekt-Offset. Nutze validierte Grip Pose statt doppelter Fingerlogik. Quaternions korrekt interpolieren, reale Frame-/Sample-Zeit vom Timeline-Vertrag. Testclip darf Phasen fixture-basiert definieren; Produktion verwendet existierende Timeline. |
| `src/storypipe/render3d.py` | Bestehende `build_job`, `run_job`, `validate_output`-Prinzipien wiederverwenden (lokale gehashte Inputs, gepruefte argv, RGBA, projected points). Der aktuelle Vertrag kennt nur ein Modell und `import_layer` verlangt einen stationaeren Pivot. Nicht Schutz deaktivieren. Versioniert mehrere Assets/volle Szenenlayer oder explizit gepruefte Frame-Transforms ergaenzen, erst bei Produktionsintegration. |
| `src/storypipe/ik.py`, `rigmotion.py`, `interact.py`, `compose.py`, `timeline.py` | Erst nach visueller Freigabe: vorhandene Arm-IK erreicht Wrist target, Prop-Verben und Wortanker bleiben autoritativ; kompatible 3D-Hand/Prop-Szenenlayer an korrekte 2D-Arm-Anker und Occlusion binden. Keine zweite Pipeline. |
| Tests/Doku | Bestehende zutreffende Tests behalten; Tests fuer ueberholten SVG-PoC gezielt entfernen/ersetzen, nicht Legacy-Regressionen. Acceptance, Negativtests, Integration, reale private Serien-Tests mit dokumentiertem Status, maschinenlesbare Provenance. |

### Gate 2 — Exakte Pose- und Transform-Semantik

Handhold v3 `.pose.json` besitzt `format`, `version`, `skeleton`, `handedness`, `stable`, `handBone`, `bones[]` (name, restQuaternion, quaternion, delta), `restPoints`, `objectAtRest`, `objectInHandBone`, optionale `arm` und `secondHand`. `quaternion` ist lokal; `delta` ist eine Rotation ab Restpose im Modellraum, NICHT einfach ein lokaler Bone-Quaternion. Verwende exakt dieselbe GLB und denselben Bind-Stand fuer den ersten Slice. Kein Raten bei Bone-Namen, keine naiv kopierten Euler-Winkel; bei Retargeting Restpunkte/Basen/Skala korrekt transformieren und durch Roundtrip belegen. Vollstaendige Bone-Zuordnung, Quaternion-Norm, endliche Werte, invertierbare Transforms, handedness und Assethash pruefen. Keine selbst erfundenen `arm`-Daten, wenn Handhold fuer eine isolierte Hand `arm:null` liefert.

Vertrag fuer einen geprueften Grip Asset (minimaler Zielinhalt, vorhandene Registry-Schemata erweitern statt paralleler DB):
- Engine-eigene Asset-ID und Schema-Version, Quell-Commit/Toolversion, Hand-/Prop-Asset-IDs und SHA256, Charakterprofil, Handseite, Grip-ID und Eingabeparameter.
- Native Handhold Pose v3 als gehashte Quelle; validierte Bone-Zuordnung, Bind Pose, lokal oder eindeutig benannte Koordinaten; reproduzierbare Transform-Konvertierung. Objekt relativ zum Hand-Bone (`objectInHandBone`: position/quaternion/scale).
- Technische Checkwerte/Einheiten/Grenzen, zugehoerige Review-ID und Freigabe getrennt, invalidieren bei geaenderter Geometrie, Bind Pose, Pose, Solverversion, Input oder Check-Regel. Nur approved/frozen Daten fuer freigegebene Produktion.

Transform-Invariante beim Halten: `T_world_prop(frame) = T_world_handBone(frame) @ T_handBone_prop` (Spaltenvektor-Konvention; tatsaechliche Matrix-API verifizieren). Beim Greifkontakt aus der genehmigten Pose die Handzielmatrix ableiten (`T_world_handBone = T_world_prop @ inverse(T_handBone_prop)`). Vor Kontakt besitzt der Prop seine World Pose; bei Kontakt Parent-Wechsel ohne Sprung, beim Loeslassen letzte World Pose erhalten und physikalisch plausible Platzierung pruefen. Der Arm folgt dem Wrist-Ziel; nicht umgekehrt ein Objekt durch das Handmesh ziehen. Nur eine Autoritaet fuer Parent/Transform. Rotationszentrum am Objekt/Hand-Bone, nicht unabsichtlich um Weltursprung. Objektgeometrie, sichtbares Etikett/Deckel und Collider teilen Transformation. Feste Kamera pro Testview und gleiche Welt-/Pixelprojektion fuer Hand, Prop und Unterarm. Teste nicht nur Frame-Positionsdaten, sondern Mesh-Vertices nach Skinning.

### Gate 3 — Geometrie und Stil, dann Kontakt, dann Bewegung

- Mesh einmal laden, tatsaechlich gerendertes SkinnedMesh mit skinIndex/skinWeight, korrekter Skelettzuordnung, normalisierten Gewichten; deformed Vertex-Deltas bei Posewechsel messen. Negativfixture mit fehlendem Skinning oder Primitiv-Hand muss fehlschlagen. Keine blossen String-/Klassenname-Checks, die ein unsichtbares Dummy-Mesh bestehen koennte. Tatsächlich sichtbare Hand-Meshes inventarisieren und rendern; nur Mesh/Gewichte, keine visuelle Garantie aus Topologie.
- Katulu-Form und Farb-/Konturprofil gegen tatsaechliches Serienasset/PHR-03 pruefen. Stilparameter in Serien-/Charakterdaten, keine beliebige handweite Mesh-Skalierung nach dem Solve. Front, 3/4, Profil und Rueckseite: offen, Faust, Zeigen und Greifpose. Anatomie, Daumenballen, Handgelenk/Unterarm, Silhouette. Sichtbare Fehler vor Kontaktphase beheben. Falls Build keine Bild-/Videovisualisierung besitzt, ehrlich `BLOCKED_VISUAL`, nicht erfundene Sichtpruefung; externer frueher Mesh-Review ist dann die guenstigste Ausnahme.
- Flasche: Geometrie aus Serienreferenz und kalibrierten Abmessungen, geschlossener Prop-Mesh fuer Kollisionspruefung, identische sichtbare und Kollisionsskala, Schild/Deckel proportional. Kein separater Label-Layer ueber der Hand. Bestehenden Handhold-Check bevorzugt wiederverwenden, einschliesslich QA fuer tatsaechliche geskinte Haut. Dokumentierte Upstream-Skripte `scripts/game-holds.mjs`, `scripts/hold-check.mjs`, `scripts/motion-check.mjs` und `src/check/poseCheck.ts` auf Eignung pruefen; keine Behauptung, Whole-body Checks funktionieren auf 2D-SVG-Rig. Fuer isolierte Hand geeignete Hand-/Mesh-Checks wiederverwenden; nicht anwendbare Ganzkoerper-Checks explizit N/A und betroffene Hybrid-Checks separat ausfuehren. Kein Fake-Skelett nur um Tests gruen zu bekommen.
- Handhold Motion-Format v1 (nur wenn geeignet): `format: handhold-motion`, `version:1`, `axes:gltf`, `character` GLB, `bones`, `rest` (world pos+quat), `items` mit lokalen OBJ-Meshes in m, `clips` mit fps, contacts (`from`, `to`, `maxSlipMm`), `frames[].t/bones/items` Welttransforms. Nutze realen exportierten Arm-/Hand-Test-Rig falls fuer den Checker benoetigt. Niemals eine andere Geometrie pruefen als die, die im Test gerendert wird. Integrierte 2D-Koerper-/Arm-Verdeckung, Wrist-Anschluss und Reach separat pruefen.
- Tisch-/Bodenreferenz, feste Kamera, Flasche vollstaendig sichtbar. Phasen approach -> close -> hold -> lift -> rotate -> place -> release, pro Ansicht alle Frames. `--frames all`, aktuelle PNG-Sequenzen mit FFmpeg encodieren; Aufloesung/FPS/Dauer pruefen, kein stale/sibling Render. `hold`/`lift` unterscheiden sich im Weltkoordinatensystem und in der stationaeren Bildprojektion. Kein Tracking-Crop als einziger Bewegungsnachweis. Sowohl rechte als auch linke Hand mit passenden spiegelbaren oder separaten Assets pruefen. Zunaechst eine Flasche; nach Erfolg Smartphone als zweiter Formtyp. Unsupported Grip/Prop mit explizitem Fehler, kein behauptetes universelles Greifen.

### Gate 4 — QA vor Uebergabe (nicht die Testanzahl)

Vor Implementierung unveraenderliche Fixtures, Referenzen, Messgroessen, Einheiten, Limits und Messmethoden im Acceptance-Vertrag festlegen. Handhold nennt z. B. 2 mm Hautpenetration fuer Haende und 1 mm maxSlipMm als Default; das sind Upstream-Werte, KEINE bereits abgenommenen Katulu-Toleranzen. Kalibriere auf echte Handgroesse/Renderauflösung, begruende strengere oder andere Werte vor Tests; kein Lockern nach FAIL ohne Review. Keine sichtbaren groben Fehler trotz numerischer Toleranz.

| Gate | Erforderlicher positiver Nachweis | Negativtest (muss FAIL) |
|---|---|---|
| Rig | tatsaechlich sichtbares GLB-SkinnedMesh, valide Bind-/Bone-Zuordnung und Skin-Deformation | ungeskinnte/primitive Hand; falsche Bone-Map; unveraenderte Vertices |
| Grip | unterschiedliche relevante Fingerkontakte, Daumenopposition wo passend, tatsaechlich verformte Haut vs. Prop-Oberflaeche | Handflaeche/Daumen durch Flasche; fehlende Opposition; falscher Massstab |
| Bewegung | kontinuierliche Phasen, stabiler Hand-Prop-Offset, kontrolliertes Abstellen, kein Sprung | abrutschender Griff; vorzeitige Prop-Bewegung; fehlender Lift |
| Kamera | unveraenderte View-/Projection-Matrix pro Testclip; klarer Weltbezug | Kamera verfolgt Hand/Flasche und verdeckt Lift |
| Renderer/Artifacts | validierte job-/asset-/renderer-hashes, Frame-ID-Vollstaendigkeit, richtige Aufloesung/FPS, echter neuer Three.js-MP4 | fehlender Node/Browser, fehlende/alte Frame-Datei, falscher Renderer, falsches Video, fehlender Hash |
| Regression | bestehende Engine-Tests und echte gepinnte Serien-Fix-Tests E-1/E-6/E-7; E-5-Grenze dokumentiert; caption FPS korrekt | Regression oder Pflichtcheck skipped; keine PASS-Behauptung nur aus Testzahl |
| Visual | Build hat tatsaechliche Bilder/Clips geprueft: Anatomie, Silhouette, Thumb, Kontakt, Stil, Motion, Unterarm, Perspektive; Checkliste mit konkreten Bild-/Frame-Belegen | unbeurteilte Bilder, alte SVG-Videos, unvollstaendige Referenzen -> nicht READY |

Mindestens ein Test reproduziert den alten bekannten Fehler (RED) vor Fix und wird nach Fix GREEN; bei den uebrigen Negativfaellen kontrollierte Mutations-/Fixture-Tests. Kein Selbstfreigabe-Trick mit Handhold `--unreviewed`: technisches PASS und pending Review getrennt. Bestehende StoryPipe-Tests mit `pytest`, npm-Tests/Typecheck nach tatsaechlichem Paketstand, Exit-Codes, git status, Abhaengigkeits-Locks protokollieren. Kein erfundener erfolgreicher Run. Keine pauschale Vollsuite in jeder kleinen Iteration: betroffener Gate-Check zuerst, vollstaendige Regression erst am Uebergabepunkt.

### Gate 5 — Reproduzierbare Uebergabe an GrokBot

Ein einziger dokumentierter lokaler StoryPipe-Befehl (bestehendes `storypipe procedural-hand --experimental --json` soweit passend) muss in einer frischen gepinnten Umgebung die Abnahme reproduzieren. Neues immutable Run-Verzeichnis; Manifest mit Engine-/Serie-/Upstream-/Asset-/Renderer-Commits/Hashes, aufgeloeste Inputs, gepruefte Pose-/Motion-Daten, tatsaechlicher stdout/stderr + Exit Codes, PNG-Sequenzen, drei vollstaendige Three.js-MP4s, Kontakt-/Fehler-Sheets, Referenzbilder, Review.md und SHA256-Dateiliste. ZIP ohne lokale absolute Pfad-Abhaengigkeit fuer die Sichtpruefung; fuer Reproduktion dokumentierte private Serie/Assets erforderlich. Keine privaten Serienassets oder Secrets in oeffentliche GitHub-Kommentare. Review-Paket ueber zugaenglichen privaten Speicher/Serienrepo; nicht nur lokaler Desktop-Pfad. Keine neue UI.

Status in Draft PR #1: `IN_PROGRESS` -> `READY_FOR_REVIEW` ausschliesslich bei vollstaendigem Gate 0-4 PASS (Builder-Sichtpruefung als solche markieren). Review-ID, exakter Engine-HEAD, Serien-Pin, upstream Pins, Manifest-Hash, erreichbares Paket, QA-Summary, reproduzierbarer Befehl, konkrete offene N/A. Einmal pro Hash/Review-ID. Bei technischer/visueller Blockade `BLOCKED` mit Befund, nicht `READY`. Build reagiert auf `VISUAL_FAIL` nur im betroffenen Gate. Kein wiederholtes kostenpflichtiges blindes Polling; wenn Agent-Umgebung kein echtes Warten/Scheduler unterstuetzt, nach eigenem Arbeitsschritt pruefen und Status hinterlegen. GitHub-Kommentar ist Koordination, kein Hintergrunddienst.

### Gate 6 — Produktion (erst nach unabhaengigem VISUAL_PASS + menschlicher Freigabe)

- Existierende Episode-Plan-/Prop-Verben, Action-ID, Wortanker, Timeline, Arm-IK und Compose-Vertraege erweitern, kein neues Autorenformat. Opt-in `hand_mode: procedural` nur wenn tatsaechliches Schema dies unterstuetzt/validiert; bestehendes SVG-Verhalten fuer alte Plaene erhalten, nie stiller fallback im prozeduralen Modus.
- `render3d.import_layer` verweigert bewegten projected pivot; nicht diesen Guard entfernen. Nutze feste Full-Canvas-/Shot-Canvas-Projektion fuer transparente 3D-Layer mit gleichem festen Pixelursprung oder explizit versionierte per-frame transforms/anchors, die vom Compositor konsumiert und getestet werden. Bestehende `render3d` Validierung fuer Hashes, Frame IDs, RGBA, Pfade, projected points erweitern. Mehrere Asset-Inputs und echte Tiefen-/Maskenstrategie pruefen; Hand und Prop immer zusammen rendern. Keine doppelte Flasche im SVG-Layer; korrekte Verdeckung von 2D-Aermel, Hand, Prop, Koerper und Tisch. Ein Scene Contract, eine Kamera und ein Zeitraster; Transparenz alleine loest keine 2D/3D-Tiefenkonflikte.
- S2 echte Serie: reach, hold, lift, rotate, place, release mit vollem Katulu-Koerper, korrekter Pose-/Outfit-/Kamera-/Viseme-Kontinuitaet. Belege wrist anchor / Hand-Prop-Transform / Projektionsgleichheit / Action-Coverage / keine doppelte Komposition. Danach S1-S3/Legacy-Regression, selektiver Rerender. Menschlicher Review fuer Produktionsaktivierung/Release bleibt getrennt.

## GrokBot — verbindlicher unabhaengiger Review-Auftrag

- Nutze Draft PR #1 als Koordinationspunkt. Warte auf eine neue `READY_FOR_REVIEW`-ID mit Gate-Bericht und erreichbarem Paket. Alte ID PH-REV-20261212-1348 ist abgelehnt. Keine erneute Kapsel-Review, keine neuen SVG-Griffbibliotheken, keine eigenen Engine-Aenderungen. Solange keine neue ID vorliegt: keine erneute kostenpflichtige Review des gleichen Stands; nach eigenem Arbeitsschritt pruefen, oder tatsaechlich unterstuetztes Monitoring nutzen. Kein Versprechen dauerhafter Agenten-Ausfuehrung ohne Runtime.
- Pinned Engine-/Serie-/Asset-/Tool-Versionen und Manifest verifizieren; Tests mit dem dokumentierten Befehl eigenstaendig ausfuehren (nicht bloss die Build-MP4 oeffnen). Pruefe tatsächliche neue Three.js-Videos und technische Logs. Technische Abweichungen `BLOCKED` oder `VISUAL_FAIL` mit konkretem Gate/Frame/Referenz, nicht PASS.
- Vergleiche mit PHR-03, Anatomie, Thumb, Silhouette, Fingerordnung/Verformung, Kontakt, Tiefenverdeckung, Wrist-/Unterarm, Proportionen/Farbe, stationaerer Lift/Place, Front/3/4/Profil. Annotierte Bilder und genaue Befunde, Commit und Manifest-Hash. Keine falsche Abnahme aus Testzahl oder allein aus Collider-Messungen. Hashgebundener `VISUAL_PASS` bedeutet isoliert akzeptiert, nicht Release oder Produktionsintegration.
- Nach menschlicher Freigabe und neuer integrierter Build-Version: eigenstaendig S2 mit vollstaendigem Katulu ueber regulaeren Vertrag rendern; danach S1-S3/Legacy. Jeweils getrennte Freigabe, keine eigenmaechtige Main-/PyPI-Aktion. Ergebnisse in PR, private Medien in privatem Serienrepo.

## Cross-Domain Sign-Off

| Domain | Status | Note |
|---|---|---|
| KISS | geeignet | vorhandene CLI/GLB; keine neue App oder Solver-Port ohne Bedarf |
| SOLID/DRY | geeignet als Design | Asset-Solve, Timeline und Renderer klare Besitzer; kein doppeltes Rig |
| Security | bedingt | gehashte lokale Inputs, keine Shell, Timeout, validierte Pfade, Lizenz/Secrets, gepinnte Dependencies |
| UI/UX | nicht betroffen | CLI/Review statt Studio |
| Scaling | bedingt | Grip-Cache pro exakter Asset-/Solver-Version; nicht pro Frame neu loesen |
| Testability | bedingt | vorhandene QA-Tools plus echte Hybrid-Tests/Negativfixtures; noch nicht ausgefuehrt |
| Maintainability | bedingt | Versions-/Lizenz-/Asset-Mapping offen, keine Kopie eines kompletten Frontends |

## Confidence / offene Fragen

Architektur und konkreter erster Schnitt gut begruendet; End-to-end-Eignung nicht validiert. Offene Blocker: tatsaechlicher gepinnter Handhold-Lauf auf dem lokalen Mac, GLB-/Bone-Mapping und Katulu-Stil, geeignete Mesh-QA auf isolierter/hybrider Hand, exakter Transform-Roundtrip, benoetigte Versionierung der bewegten 3D-Layer. Procedural Arm Rig ohne nachgewiesene Lizenz nicht direkt integrieren. Keine vorab festgelegte LOC-Schaetzung, keine Behauptung dass ungepruefter Code exakt funktioniert. Quellen und Abnahmekriterien statt falscher Sicherheit.

## Ready for /implement

YES fuer Gate 0 und die daraus nachweisbar folgende isolierte Integration; NO fuer regulaere Produktionsaktivierung ohne bestandene Gates/visuelle Freigabe. Die Arbeitsanweisung gilt als Design, keine bereits implementierte Funktion. Keine Repository-Datei geaendert. Dieses Dokument im lokalen Projekt unter `.qa/design/storypipe-hand-integration.md` ablegen; daraus Acceptance ableiten. Design nicht in mehrere neue Architekturen aufteilen. Bei belegtem Blocker gezielt eskalieren statt raten.

## Spatial Hand & Arm Integration (Erweiterung zu G04 / G07 / Issue #11)

Ergaenzt bestehende Gates G02–G07 ohne konkurrierende Architektur oder doppelte Tickets:

- **G02 (Grip-first & Handorientierung):** `GripZoneSpec`, `solve_wrist_from_prop_grip`, `verify_hold_binding_invariant`, `prop_world_from_reference` und deterministischer Episodenplan-Parser `parse_spatial_hand_action` in `src/storypipe/procedural/handhold_grip.py`.
- **G03/G04 (Gemeinsamer Szenenraum, 3D-Arm-IK & Kamera-Paritaet):**
  - `src/storypipe/procedural/scene.py`: gemeinsame Weltkoordinaten (`+X/+Y/+Z`, Meter), exakt paritaetische Three.js View-/Projection-Matrizen (`camera_view_matrix`, `camera_projection_matrix`, `project_world_point` fuer `orthographic` und `perspective`), und Doppelkamera-Schutz (`assert_no_double_camera_transform`).
  - `src/storypipe/procedural/arm_ik.py`: 3D Shoulder–Elbow–Wrist Kette (`solve_arm_ik_3d`) mit konstanten Segmentlaengen, Pole-Target, Gelenk-Limits, Erreichbarkeits-Clamping ohne unkontrollierte Streckung und stetiger Twist-Entwicklung; Legacy-2D `src/storypipe/ik.py` bleibt unveraendert.
  - `experimental/procedural-hand-three/src/app.js` & `render.mjs`: gemeinsamer WebGL-Tiefenpuffer (Katulu-Torso/Kopf/Tisch/Artikulierter Arm/geskinnte Hand/Prop), Orthographic + Perspective inkl. Per-Frame-Kameraschnitten, und `inspectFrame` (Projektions-, Oberflaechennormalen- und Pixel-Zensus).
- **G05/G06 (Testszene & Reproduzierbarkeit):** Deterministische 10-Phasen-Testszene (`build_ten_stage_spatial_job`) und Behind-Body-Occlusion-Test (`build_behind_body_occlusion_job`) in `src/storypipe/procedural/spatial_scene.py`, Rendering-Skript `scripts/run_spatial_hand_arm_demo.py`, ausfuehrbare Geometrie-/Transform-/Pixel-Tests in `tests/test_spatial_hand_arm.py`.
- **G07 (Bewegte Anker ohne Schutzabbau):** Separater Pfad `render3d.validate_moving_output` / `render3d.import_moving_layer` (`storypipe.render3d.moving_output/1.0`) unter Beibehaltung des Fixed-Pivot-Guards in `render3d.import_layer`. Aktivierung in der regulaeren Episodenproduktion (`produce.py`) bleibt bis nach externer G06-Sichtabnahme gesperrt.
