# 정답지와 다른 값 요약

`tools/local_assets/known_diffs.json`의 항목 438개를 파일과 이유로 묶었다. 근거(번들, path_id)는 그 파일에 있다. 2026-12-24 전체 변환(로비 290개, 정답지 2026.1221.0) 기준이며, 여기 적힌 것 말고 설명되지 않은 차이는 없다.

| 파일 | 차이 수 | 이유 |
|---|---:|---|
| `lobby_chat_anchors.json` | 38 | 정답지 누락: thinkOffset 필드가 없다 |
| `lobby_chat_anchors.json` | 4 | 정답지에 thinkOffset 필드가 없다(기존 항목을 보존하는 병합의 누락). 원본 프리팹에는 Think 노드가 있다 |
| `lobby_chat_anchors.json` | 4 | GL/Teen 로비: JP 원본에 없다 |
| `lobby_chat_anchors.json` | 1 | 원본 Talk 위치의 y 는 -231 인데 정답지는 -190 이다 |
| `lobby_ikzones.json` | 414 | 정답지(원본 스크립트)가 끌기 값에 조상 뼈의 배율까지 곱했다 |
| `lobby_ikzones.json` | 19 | 정답지가 대체: Shiroko_ridingsuit 프리팹 값을 shared 로 빌려 썼다 |
| `lobby_ikzones.json` | 4 | GL/Teen 로비: JP 원본에 없다 |
| `lobby_bodytouch.json` | 6 | 정답지가 대체: Shiroko_ridingsuit 프리팹 값을 shared 로 빌려 썼다 |
| `lobby_bodytouch.json` | 4 | GL/Teen 로비: JP 원본에 없다 |
| `lobby_balloon_padding.json` | 20 | 로비가 아닌 프리팹(공용·시나리오): 어느 로비도 쓰지 않는다 |
| `lobby_balloon_padding.json` | 9 | 정답지가 소문자 로비 키로 손수 저장했다 |
| `lobby_transforms.json` | 4 | 정답지가 대체: 배경 골격 Yuzu_bg 대신 대소문자만 다른 컨테이너 Yuzu_BG 를 읽었다 |
| `lobby_transforms.json` | 2 | 정답지 누락: 배경 골격이 있는데 bg 항목이 없다 |
| `lobby_aspect_scale.json` | 6 | 정답지 누락: nodes 가 비었지만 원본 offsetSettings 에 0 이 아닌 값이 있다 |
| `spine_page_family.json` | 7 | 로비가 아닌 키의 빈 항목(페이지 0개) |
| `lobby_mat_family.json` | 3 | GL/Teen 로비: JP 원본에 없다 |
| `lobby_page_queues.json` | 7 | 로비가 아닌 키의 빈 항목(페이지 0개) |
| `students_data.csv` | 25 | 정답지 이름에 공백·후리가나·오기가 섞였다 |
| `students_data.csv` | 1 | 정답지는 성을 가타카나로 적었다 |
| `lobby_display_names.json` | 5 | 정답지는 한국어를 글로벌판 표에서만 읽어 비어 있다 |
| `lobby_dialog_types.json` | 2 | 표에 없는 순번의 대사다 |
| `char_profiles.json` | 272 | 한국 성우는 글로벌판 표에만 있다 |
| `char_profiles.json` | 16 | 로비가 없는 캐릭터(더미·다른 형태)의 별칭이라 플레이어가 찾지 않는다 |
| `char_profiles.json` | 13 | 정답지의 문구가 지금 표에 없다 |
| `char_profiles.json` | 12 | 로비가 없는 캐릭터(더미·다른 형태)의 프로필이라 플레이어가 찾지 않는다 |
| `char_profiles.json` | 5 | 정답지의 띄어쓰기가 표와 다르다 |
| `char_profiles.json` | 1 | 정답지는 다른 캐릭터를 가리킨다(Erika_default). 이 이름의 로비는 CH0076 의 것이다 |
| `char_profiles.json` | 1 | 정답지는 다른 캐릭터를 가리킨다(Mutsuki_Newyear). 이 이름의 로비는 Mutsuki_default 의 것이다 |
| `char_profiles.json` | 1 | 정답지에만 '発明している。' 뒤에 공백이 있다 |
| `lobby_voice_schedule.json` | 263 | 정답지를 손으로 적어 음성 없는 애니메이션이 빠졌다 |
| `lobby_voice_schedule.json` | 178 | 정답지를 손으로 적어 값이 모두 0 이다 |
| `lobby_voice_schedule.json` | 111 | 정답지가 본체가 아니라 배경 skel 을 읽었다: 본체에만 있는 애니메이션이다 |
| `lobby_voice_schedule.json` | 34 | 정답지가 이 애니메이션의 음성 이벤트를 빠뜨렸다 |
| `lobby_voice_schedule.json` | 14 | 정답지를 손으로 적어 skel 에 폴더가 없다 |
| `lobby_voice_schedule.json` | 12 | 정답지가 본체가 아니라 배경 skel 을 읽었다 |
| `lobby_voice_schedule.json` | 10 | 정답지가 본체가 아니라 배경 skel 을 읽었다: 같은 이름의 애니메이션이라도 길이와 타임라인이 다르다 |
| `lobby_voice_schedule.json` | 7 | 정답지가 음성 이벤트를 빠뜨린 애니메이션만큼 적다 |
| `lobby_voice_schedule.json` | 5 | 우리만 만드는 칸이다 |
| `lobby_voice_schedule.json` | 4 | 글로벌판에만 있는 로비 |
| `lobby_voice_schedule.json` | 4 | 정답지가 본체가 아니라 배경 skel 을 읽었다: 배경에만 있는 애니메이션이다 |
| `lobby_subtitle.json` | 664 | 행 수와 음성 수가 다른 묶음에서 정답지는 한 행만 붙이거나 다른 행을 붙였거나 비워 두었다 |
| `lobby_subtitle.json` | 274 | 플레이어가 찾지 않는 별칭이다 |
| `lobby_subtitle.json` | 211 | 표에 없는 순번이다 |
| `lobby_subtitle.json` | 106 | 정답지가 같은 학생의 다른 행을 이 음성에 붙였다 |
| `lobby_subtitle.json` | 31 | 정답지가 같은 학생의 다른 의상 로비 대사를 섞었다 |
| `lobby_subtitle.json` | 5 | 정답지의 문구가 지금 표에 없다 |
| `lobby_subtitle.json` | 5 | 인사·효과음에 다른 묶음의 대사를 붙였다 |
| `lobby_subtitle.json` | 2 | 정답지에만 끝 공백이 있다 |
| `clip_graph.json` | 11,052 | 정답지는 두 필드를 모든 로비에서 null 로 남겼다 |
| `clip_graph.json` | 54 | 정답지는 이 로비의 지연 필드를 null 로 남겼다 |
| `lobby_spine_pools.json` | 18 | 정답지에는 같은 로비가 원래 표기와 소문자 표기로 두 번 들어 있다 |
| `lobby_soundkeys.json` | 3 | 같은 효과음이 새 번들로 옮겨졌다 |
| `clip_intro_mix.json` | 2 | 로비마다 다른 값의 최빈값이다 |
| `lobby_timelines.json` | 153 | 정답지는 이름이 정확히 'Control Track' 인 트랙만 읽었다 |
| `control_windows.json` | 326 | 정답지는 예전 activation_windows 가 놓친 파티클만 실었다 |
| `control_windows.json` | 6 | 정답지는 한 파티클을 여러 클립이 켤 때 일부만 실었다 |
| `activation_windows.json` | 125 | 정답지는 켜고 끄는 오브젝트를 이름으로 찾아, 이름이 같은 다른 오브젝트의 구간을 적용했다 |
| `activation_windows.json` | 120 | 정답지의 구간 표가 이 다섯 로비의 파티클을 거의 빠뜨렸다 |
| `activation_windows.json` | 101 | 재질이 없어 그려지지 않는 파티클이라 정답지는 입자 표와 구간 표에 모두 싣지 않았다 |
| `activation_windows.json` | 39 | PlayableDirector 의 m_WrapMode 가 None(2) 이고 ControlTrack 의 postPlayback 이 Revert 라 타임라인이 끝나면 프리팹의 처음 상태(켜짐)로 돌아온다 |
| `activation_windows.json` | 12 | 정답지는 ControlTrack 이 켜는 이 파티클들을 control_windows 에만 싣고 구간 표에는 넣지 않았다 |
| `activation_windows.json` | 12 | FX_ALL 의 ControlPlayableAsset 은 postPlayback=Revert, PlayableDirector 는 m_WrapMode=None(2) 이고 프리팹에서 켜져 있어 타임라인이 끝난 뒤에도 보인다 |
| `activation_windows.json` | 11 | 자신이나 중간 조상이 프리팹에서 꺼져 있고 아무 트랙도 켜지 않아 게임에서 보이지 않는다 |
| `activation_windows.json` | 10 | 정답지는 부모의 구간만 적었다 |
| `activation_windows.json` | 8 | 녹화된 m_IsActive 의 경로가 트랙에 묶인 노드 아래에 없어 게임에서 아무것도 켜지 않는다 |
| `activation_windows.json` | 6 | 녹화된 m_IsActive 가 내내 0 이라 게임에서 보이지 않는 파티클이다 |
| `activation_windows.json` | 3 | 한 오브젝트를 켜는 ControlTrack 클립이 둘이다 |
| `activation_windows.json` | 2 | 정답지 값이 빈 객체다 |
| `activation_windows.json` | 1 | 정답지의 네 파티클은 지금 프리팹에 없다 |
| `activation_windows.json` | 1 | 구간을 준 트랙이 PlayableDirector 의 어떤 오브젝트에도 묶여 있지 않아 게임에서 아무것도 켜고 끄지 않는다 |
| `flash_curves.json` | 12 | 정답지는 곡선만 싣고 볼륨 프로필 값을 빠뜨렸다 |
| `flash_curves.json` | 4 | 글로벌판(teen, gl)에만 있는 로비다 |
| `flash_curves.json` | 4 | 정답지는 'Recorded' 트랙만 보고 플래시가 없다고 적었다 |
| `flash_curves.json` | 2 | 볼륨의 sharedProfile 이 비어 있어 게임에서 화면을 바꾸지 않는다 |
| `flash_curves.json` | 2 | 플래시 스프라이트의 초록이 0.9198 에서 1 로 변한다 |
| `flash_curves.json` | 1 | 정답지에 플래시가 없다는 메모만 있다 |
| `flash_curves.json` | 1 | 손으로 적은 값이다 |
| `flash_curves.json` | 1 | 지금 프리팹에는 흐림 볼륨(_D)이 없다 |
| `flash_curves.json` | 1 | 세기 곡선의 경로가 트랙에 묶인 노드 아래에 없어 게임에서 볼륨을 움직이지 않는다 |
| `lobby_post_config.json` | 4 | 글로벌판(teen, gl)에만 있는 로비다 |
| `lobby_post_config.json` | 1 | 정답지는 PPV_C 의 대비를 뺐다 |
| `lobby_post_config.json` | 1 | 볼륨의 sharedProfile 이 비어 있어 게임에서 화면을 바꾸지 않는다 |
| `lobby_post_config.json` | 1 | 원작자가 손으로 적은 값이다 |
| `lobby_post_slots.json` | 5 | 같은 프리팹의 키를 정답지가 잘못 만들었다 |
| `lobby_post_slots.json` | 2 | 원작자 도구의 형식 이름과 파일 경로다 |
| `lobby_post_slots.json` | 1 | 정답지가 플래시 표에 노출 곡선이 없어서 붙인 표시다 |
| `lobby_post_slots.json` | 1 | 세기 곡선의 경로가 트랙에 묶인 노드 아래에 없어 게임에서 볼륨을 움직이지 않는다 (flash_curves 와 같은 이유) |
| `lobby_light_tier.json` | 4 | 글로벌판(teen, gl)에만 있는 로비다 |
| `lobby_particles.json` | 5,248 | 정답지는 방출이 꺼진 일부에만 이 값을 적었다 |
| `lobby_particles.json` | 3,484 | 정답지는 프리팹에 저장된 뼈 자세로, 우리는 골격의 기본 자세로 계산한다 |
| `lobby_particles.json` | 1,302 | 번들의 외부 파일 번호다 |
| `lobby_particles.json` | 894 | 정답지는 root 뼈 노드를, 우리는 그 부모(골격 원점)를 기준으로 잡는다 |
| `lobby_particles.json` | 660 | URP 기본 재질이다 |
| `lobby_particles.json` | 653 | 플레이어가 읽지 않는 값이다 |
| `lobby_particles.json` | 105 | 시작 색 모드가 RandomColor(4)인데 정답지는 쓰지 않는 두 색 값을 적었다 |
| `lobby_particles.json` | 98 | 정답지의 위치·축이 원본 Transform 을 차례로 곱한 값과 다르다 |
| `lobby_particles.json` | 14 | 재질 이름과 같은 이름의 다른 텍스처를 한 로비가 함께 쓴다 |
| `lobby_particles.json` | 8 | 설명용 값이다 |
| `lobby_particles.json` | 7 | 정답지에 이 재질의 정보가 없다 |
| `lobby_particles.json` | 4 | PC 판 프리팹에는 이 파티클(BLK Dust)이 없다 |
| `lobby_particles.json` | 2 | 로비가 아니며 파티클이 하나도 없다 |
| `custom_data_curves.json` | 4 | PC 판 프리팹에는 이 파티클(BLK Dust)이 없다 |
| `alignment_roll.json` | 6 | 정답지가 4.94° 크다 |
| `mesh_geom.json` | 110 | 플레이어가 읽지 않는 값이다 |
| `lobby_extra_mesh.json` | 122 | 조상 노드의 위치·배율 목록이다 |
| `lobby_extra_mesh.json` | 70 | 정답지는 층 뼈 아래의 메시를 px 로 바꾸지 않았고(100배 작다), 골격 밖의 메시는 골격 원점의 높이 962px 을 빼지 않았다 |
| `lobby_extra_mesh.json` | 60 | 메시를 적은 순서가 다르다 |
| `lobby_extra_mesh.json` | 19 | 정답지에는 회전이 없어 기울어진 빛줄기가 똑바로 놓인다 |
| `lobby_extra_mesh.json` | 10 | 골격이 그리는 배경이다 |
| `lobby_extra_mesh.json` | 7 | 정답지가 이 값을 적은 뒤에 플레이어가 additive_0 과 alpha_blend_distort 를 그리게 됐다 |
| `lobby_extra_mesh.json` | 3 | 정답지를 만든 사람의 메모다 |
| `lobby_extra_mesh.json` | 1 | 꺼진 메시다 |
| `lobby_extra_mesh_mats.json` | 128 | all_floats 의 값을 다시 적은 것이다 |
| `lobby_extra_mesh_mats.json` | 7 | 골격이 그리는 배경이다 |
| `lobby_extra_mesh_mats.json` | 1 | 꺼진 메시다 |
| `lobby_extra_mesh_mats.json` | 1 | 이름이 같은 노드가 둘인데 정답지는 재질 하나만 적었다 |
| `lobby_extra_mesh_geom.json` | 15 | 플레이어가 읽지 않는 목록이다 |
| `lobby_extra_mesh_geom.json` | 1 | 찾지 못한 메시의 목록이며 비어 있다 |
| `lobby_extra_mesh_geom.json` | 1 | 정답지를 만든 도구의 대상 목록이다 |
| `lobby_timeline_audio.json` | 314 | 같은 효과음 SFX_Chime_FX_00 이 새 번들로 옮겨졌다 |
| `lobby_timeline_audio.json` | 61 | 정답지의 나중에 더한 로비에는 이 칸이 없다 |
| `lobby_timeline_audio.json` | 36 | 음소거된 트랙의 큐 하나를 만들지 않아 뒤의 큐가 한 칸씩 당겨졌다 |
| `lobby_timeline_audio.json` | 26 | 정답지를 만들 때 찾지 못한 소리(external_cab)라 길이가 비어 있다 |
| `lobby_timeline_audio.json` | 26 | 정답지를 만들 때 찾지 못한 소리의 표시다 |
| `lobby_timeline_audio.json` | 12 | 이름이 같고 내용이 다른 두 소리를 나누려고 우리만 path_id 를 붙인다 |
| `lobby_sfx_manifest.json` | 1,112 | 정답지를 만든 도구의 기록이다 |
| `lobby_sfx_manifest.json` | 7 | 어느 로비도 쓰지 않는 환경음 이벤트의 소리다 |
| `lobby_sfx_manifest.json` | 2 | 이름이 같고 내용이 다른 두 소리다 |
| `lobby_sfx_manifest.json` | 1 | 같은 효과음이 새 번들로 옮겨졌다 |
| `lobby_ambient.json` | 13 | 어느 로비도 쓰지 않는 환경음 이벤트다 |
| `lobby_ambient.json` | 8 | 정답지만 로비 키를 소문자로 적었다 |
| `lobby_ambient.json` | 2 | 정답지의 나중에 더한 이벤트에는 이 칸이 없다 |
| `lobby_ambient.json` | 1 | 환경음이 없는 로비라 빈 목록을 적지 않는다 |
| `lobby_ambient.json` | 1 | 정답지를 만든 도구의 기록(빈 목록)이다 |
