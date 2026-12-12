# 0.3.4 修复与证据对照

> 本文保留交接候选及其验收方法。新构建的实测结果见[发布复验](RELEASE-CHECK.md)。

本表按行为整理已能定位的修复，**不是原始 P0/P1/P2 清单**。工作区未找到可据以核对原优先级和条目编号的审计文件；不自行补编号，也不将未列出的条目标记为关闭。正式基线为 [0.3.3](../macos-v0.3.3/README.md)。

工具栏回归：`test_native_toolbar_ignores_stale_catalog_selection`。新增设置保存回归：`test_manual_settings_errors_are_redacted_before_retry`、`test_studio_and_layout_save_errors_are_redacted_and_keep_settings`。

下列用例已在 [0.3.4 冻结自测](../../macos-v0.3/build/local-candidates/candidate-wp_0xh91/repeatable-frozen-offline-report.json)中通过，报告对应 ZIP `6eb742f5…`。每行选列一个或多个可查找的用例，不代表该区域的全部覆盖。已重新核对 0.3.3 基线 DMG 与该候选 ZIP、PKG 的 SHA-256。构建清单的 67 个输入均与工作区一致，工具栏过期选区修复及其测试已打包。设置保存错误脱敏及其回归测试已打包。发现页右键菜单和双击按点击行定位的修改已打包；原生源码通过 11 项无窗口菜单与事件断言，实际鼠标交互待验。包内发布说明与工作区逐字节一致。这不代表已复验基线或候选包的桌面交互。

| 行为 | 冻结回归用例 | 尚需验收 |
|---|---|---|
| 所选下载与草稿隔离，过期搜索不污染新结果 | `test_discovery_appends_once_preserves_draft_and_executes_only_selection`；`test_same_inflight_query_coalesced_changed_query_discards_old_art_and_results` | 实际中文输入法、编辑器撤销与键盘操作。 |
| 下载准备取消后不启动服务；迟到的进度保留停止提示 | `test_cancel_while_resolving_and_after_ready_event_no_service_or_stale_rows`；`test_late_progress_preserves_stop_message_and_updates_results` | 各页面的实际停止入口及窄窗状态提示；真实服务退出。 |
| 等待服务或进入下载前收到停止请求，未开始的链接记为取消 | `test_stop_while_waiting_for_service_records_unstarted_links`；`test_unstarted_links_marked_canceled_in_report_and_queue` | 独立桌面上的实际等待与停止交互。 |
| 服务等待优先处理停止，并区分窗口退出和等待超时 | `test_service_wait_stop_before_first_probe`；`test_service_wait_stop_during_ready_probe_wins`；`test_service_wait_distinguishes_exited_helper_and_timeout` | 实际服务窗口及停止交互。 |
| 停止与部分端口就绪或窗口退出同时发生时，按取消处理 | `test_service_wait_stop_during_partial_probe_wins_over_timeout`；`test_service_wait_stop_during_helper_check_wins_over_exit` | 实际桌面的服务等待与停止交互。 |
| 选择不启动下载服务时，恢复队列控件并提示下载未开始 | `test_declining_service_start_leaves_queue_idle_with_clear_status` | 实际确认对话框与状态栏。 |
| 下载准备失败时，队列、状态栏和弹窗共用脱敏详情 | `test_prepare_failure_shows_redacted_detail_in_all_surfaces` | 实际失败对话框及焦点恢复。 |
| 等待服务超时补齐报告和队列的失败记录，保留已有结果 | `test_service_wait_failure_records_each_missing_link_once` | 实际服务窗口退出或超时后的界面提示。 |
| 失败详情脱敏后写入报告，任务未完成摘要保留结果计数 | `test_unstarted_failure_is_persisted_without_raw_auth_detail`；`test_fatal_summary_preserves_partial_counts_and_stop_state` | 实际错误对话框与状态栏显示。 |
| 冻结版工具路径隔离、旧设置读取、搬移后保留自定义编码器路径 | `test_frozen_tools_cannot_fall_back_to_build_host_installations`；`test_settings_defaults_legacy_and_boolean_roundtrip`；`test_relocate_bundled_encoder_and_preserve_custom_paths` | 实际迁移安装和跨卷启动。 |
| Unicode 路径检查及标签回执筛选 | `test_alias_comparison_rejects_missing_paths_different_files_and_hardlinks`；`test_update_active_receipts_and_skip_trash_and_appledouble` | 实际跨卷标签保存和回执更新。 |
| 复制单曲成品路径包含所有仍存在的归档格式，定位保留主文件 | `test_copy_single_track_paths_includes_all_archived_formats` | 实际右键菜单、剪贴板与 Finder。 |
| 仅成功启动的界面后台线程进入退出跟踪 | `test_failed_ui_worker_is_not_kept_in_shutdown_registry` | 实际窗口关闭与后台任务退出。 |
| 任务和报告同时失败时分别脱敏，保留另一项诊断 | `test_task_and_report_errors_are_redacted_independently` | 实际弹窗排版。 |
| 报告写入失败时保留完成统计和停止状态，不展示未写入的报告路径 | `test_report_write_failure_preserves_completed_and_stopped_counts` | 实际错误弹窗、状态栏及交互恢复。 |
| 下载准备线程启动失败时，恢复队列控件并将待处理链接标为失败 | `test_download_preparation_worker_start_failure_releases_controls` | 实际队列与重试操作。 |
| 发现页清空缺失字段、忽略异常日期，时长异常不影响后续曲目 | `test_hero_clears_missing_metadata_and_ignores_invalid_release_dates`、`test_catalog_invalid_duration_does_not_hide_following_tracks` | 实际列表及详情布局。 |
| 专辑或歌曲查询仅返回艺人时显示空结果；缺失曲目 ID 时跳过该行，查看时不跳转到其他曲目 | `test_filtered_catalog_without_tracks_clears_previous_selection`、`test_missing_track_id_never_queues_album_or_opens_another_selection` | 实际多选、复制和菜单操作。 |
| 多选时详情和展开专辑跟随焦点；原生事件传递选区内焦点 | `test_catalog_multi_selection_details_and_expand_follow_focus`、`test_native_discover_focus_is_independent_of_selection_order` | AppKit 实际点击与键盘焦点。 |
| 下载、转码工作线程创建失败后恢复控件，标记待下载链接失败 | `test_main_worker_start_failure_restores_download_and_transcode_controls` | 实机服务状态与重试。 |
| 空结果和歌单取消待加载封面；封面线程启动失败后切换曲目可继续加载 | `test_empty_catalog_and_playlist_cancel_pending_cover`、`test_cover_worker_start_failure_allows_next_selection` | 实际封面绘制与快速切换。 |
| 设置写入失败后恢复控件、标记待下载链接失败；任务未启动时保持当前页面 | `test_settings_write_failure_before_download_restores_controls`、`test_queue_navigation_requires_successful_task_launch` | 实际弹窗与页面切换。 |
| 目录过滤异常条目并区分损坏响应与合法空列表 | `test_invalid_itunes_rows_do_not_hide_valid_search_or_lookup_matches`、`test_bad_itunes_response_is_not_an_empty_search_when_primary_fails` | 实际网络响应。 |
| 专辑操作不回退到单曲，缺少歌单链接时保持按钮禁用 | `test_album_action_never_falls_back_to_song_or_stale_playlist_item`、`test_playlist_button_requires_link_even_after_controls_restore` | 原生按钮状态和实际点击。 |
| 目录搜索未启动时可重试同一查询，仍对进行中的查询去重 | `test_catalog_can_retry_same_query_after_worker_start_failure` | 实际发现页的提示和重试。 |
| 更新检查的后台线程未启动时恢复检查按钮 | `test_update_worker_start_failure_reenables_check_button` | 实际设置页的提示和重试。 |
| 下载重试不沿用上次尝试的归档路径 | `test_new_download_attempt_drops_stale_archived_files` | 实际队列路径菜单。 |
| 最近任务限定当前库，暂存结果不作为成品，缺失输出路径仍可查看详情 | `test_restored_report_does_not_publish_staged_audio`；`test_recent_history_skips_unusable_output_setting` | Finder 放置、跨卷路径与文件保留。 |
| 任务菜单检查过期焦点，忙碌时停止清理，保留失败项和报告 | `test_context_menu_tracks_clicked_selection_until_idle`；`test_task_menus_disable_cleanup_only_while_busy`；`test_clear_finished_rows_keeps_failed_and_active_rows` | 真实表头排序、右键菜单及 VoiceOver。 |
| 停止期间暂缓登录提示，保留停止状态 | `test_login_notice_does_not_overwrite_stop_status` | 实际任务停止与登录提示交互。 |
| 跨页任务栏动画只启动一次，隐藏时停止 | `test_task_strip_animation_starts_once_and_stops_when_hidden` | 实际窄窗布局与动画。 |
| 日志暂停滚动不停止记录，验证码提示去重且非模态 | `test_pausing_log_scroll_keeps_recording_and_copy_uses_visible_buffer`；`test_login_notice_is_nonmodal_and_deduplicated` | 桌面剪贴板和焦点行为。 |
| 原生桥接仅传递已发布的拖拽路径；音乐库按身份保留选区 | `test_drag_exports_only_absolute_published_output`；`test_library_identity_survives_reorder` | Finder 实际复制与原生控件的键盘交互。 |
| 退出等待模拟终端收尾，撤销后不重新启动 | `test_stop_waits_for_terminal_and_revoked_launch_stays_idle` | 真实窗口退出、外层挂载释放和 exFAT。 |

[静态 PKG 证据](../../macos-v0.3/build/local-candidates/installer-dyshppi9/pkg-evidence.json)对应同一 ZIP，只证明安装元数据、载荷与应用签名等静态检查通过。实际安装、桌面表现和正式便携 DMG 不能由这些测试代替。补齐原始审计清单后，应逐条关联原编号、修复、对应构建证据和未执行项。
