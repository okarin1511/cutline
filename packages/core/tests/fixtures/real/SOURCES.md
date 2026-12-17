# Real Final Cut Pro exports used as test fixtures

Every file here was exported by Final Cut Pro (File > Export XML) and published in an open source
repository under a license that allows redistribution. Files are unmodified copies. Each folder holds
the upstream LICENSE file. URLs are pinned to the commit we copied from.

Used by `packages/core/tests/test_fcpxml_real.py`.

## otio/ (Apache-2.0)

OpenTimelineIO FCPX XML adapter, `tests/sample_data`.
https://github.com/OpenTimelineIO/otio-fcpx-xml-adapter/tree/c61839e105fb035589d3ec704b1266a22089b425/tests/sample_data

| File | FCPXML | Features |
| --- | --- | --- |
| fcpx_project.fcpxml | 1.8 | project without library, clip/video/audio split clips, connected audio in gaps, secondary storyline with transitions, compound clip (ref-clip/media), transitions, markers |
| fcpx_example.fcpxml | 1.8 | library export with two projects and event clips (we snapshot the first project) |

## scene-detect/ (MIT)

ericfortis/final-cut-pro-scene-detect, `fcp-rubric`.
https://github.com/ericfortis/final-cut-pro-scene-detect/tree/a4d9534aa6e6eb55a87a56bc35d62c01feaa53c4/fcp-rubric

| File | FCPXML | Features |
| --- | --- | --- |
| 2997fps-rubric-clips.fcpxmld | 1.13 | .fcpxmld bundle, 29.97 fps cuts |
| 60fps-rubric-compound-clips.fcpxmld | 1.13 | .fcpxmld bundle, six compound clips |
| 60fps-rubric-markers.fcpxmld | 1.13 | .fcpxmld bundle, markers |

## tcx2webvtt/ (MIT)

limulus/tcx2webvtt, `fixtures/fcp`.
https://github.com/limulus/tcx2webvtt/tree/d501129aea387570779359e2437bf2fbfc1a4f1e/fixtures/fcp

| File | FCPXML | Features |
| --- | --- | --- |
| transitions-1-13.fcpxmld | 1.13 | .fcpxmld bundle, cross dissolves with audio crossfades, conform-rate |
| hard-cuts-1-13.fcpxmld | 1.13 | .fcpxmld bundle, 4K30 cuts, conform-rate |
| no-cuts-1-13.fcpxmld | 1.13 | .fcpxmld bundle, clip with video child |
| missing-metadata-1-13.fcpxmld | 1.13 | .fcpxmld bundle, clips without asset metadata |

## learninglab/ (MIT)

learninglab-studio/ll-template-ai-slack-bot, `_reference/fcpxml`.
https://github.com/learninglab-studio/ll-template-ai-slack-bot/tree/da9967a608736cc9715f1dc755ef7629c5a6d768/_reference/fcpxml

| File | FCPXML | Features |
| --- | --- | --- |
| gif-1.fcpxmld | 1.10 | .fcpxmld bundle, video filters with many params |

## openfcpxmlkit/ (MIT)

TheAcharya/OpenFCPXMLKit, `Tests/FCPXML Samples/FCPXML`. Many of these also live in
orchetect/swift-fcpxml (MIT) under `Tests/SwiftFCPXMLTests/TestResource/FCPXML Exports`.
https://github.com/TheAcharya/OpenFCPXMLKit/tree/1e4b53422c1402061329f46bfa5e0c26aec10eca/Tests/FCPXML%20Samples/FCPXML

| File | FCPXML | Features |
| --- | --- | --- |
| 23.98.fcpxml | 1.11 | 23.98 fps, audition, transitions, timeMap, chapter marker |
| 24.fcpxml | 1.11 | compound clips, transitions, timeMap retimes, conform-rate, gap |
| 25i.fcpxml | 1.10 | interlaced 25 fps, compound clip, filters |
| 29.97d.fcpxml | 1.11 | drop frame timecode |
| 360Video.fcpxml | 1.13 | 360 video format, clip with video and audio |
| Annotations.fcpxml | 1.11 | captions in a lane |
| AudioOnly.fcpxml | 1.11 | audio only clips, audio-channel-source |
| AuditionMarkers.fcpxml | 1.11 | audition of two titles |
| BasicMarkers.fcpxml | 1.9 | markers, chapter marker, title |
| CaptionSample.fcpxml | 1.13 | 45 captions |
| Complex.fcpxml | 1.11 | audio-channel-source, adjust-volume, titles, chapter markers |
| CompoundClips.fcpxml | 1.11 | nested compound clips |
| CutSample.fcpxml | 1.13 | clips with video/audio children, many filters |
| DisabledClips.fcpxml | 1.11 | disabled clips (enabled="0") |
| GeneralDemo.fcpxml | 1.14 | multicam (mc-clip, multicam media), keyframes, audio-role-source, transforms, many lanes |
| GeneralDemo13.fcpxml | 1.15 | keyframes, video elements in lanes |
| HiddenMarkers.fcpxml | 1.14 | hidden-clip-marker |
| ImageSample.fcpxml | 1.13 | still image |
| Keywords.fcpxml | 1.11 | keywords |
| MulticamMarkers2.fcpxml | 1.11 | multicam with markers |
| MulticamSampleWithCuts.fcpxml | 1.13 | multicam angle cuts |
| Occlusion.fcpxml | 1.11 | titles inside compound clips |
| Occlusion3.fcpxml | 1.11 | sync clips, captions, audio role sources, many lanes |
| PhotoshopSample1.fcpxml | 1.13 | layered Photoshop file |
| RolesList.fcpxml | 1.11 | many audio and title roles across lanes |
| StandaloneRefClip.fcpxml | 1.11 | ref-clip with markers |
| SyncClip.fcpxml | 1.11 | sync clip, audio-role-source |
| SyncClipRoles2.fcpxml | 1.11 | sync clips with roles, filter-audio |
| TimelineSample.fcpxml | 1.13 | large timeline: keyframes, retimes, transitions, secondary storylines |
| TimelineWithSecondaryStorylineWithAudioKeyframes.fcpxml | 1.13 | secondary storyline, audio keyframes |
| TitlesRoles.fcpxml | 1.11 | titles with roles |
| TransitionMarkers1.fcpxml | 1.13 | transitions between titles, markers |

## DTDs

Apple's FCPXML DTDs are marked "Copyright Apple Inc. All rights reserved", so they are not committed.
`scripts/fetch-fcpxml-dtds.sh` downloads 1.8 to 1.14 from CommandPost/CommandPost (commit
9fac6d6445811974711022437c78e46fa86d4871, `src/extensions/cp/apple/fcpxml/dtd`) and 1.15 from
TheAcharya/OpenFCPXMLKit (commit 1e4b53422c1402061329f46bfa5e0c26aec10eca, `Sources/OpenFCPXMLKit/FCPXML DTDs`)
into the gitignored `packages/core/tests/fixtures/dtd/`. The DTD tests skip unless `CUTLINE_FCPXML_DTD_DIR`
points at a folder holding `FCPXMLv1_N.dtd` files.
