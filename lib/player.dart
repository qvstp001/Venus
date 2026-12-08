import 'dart:async';
import 'dart:io';

// media_kit_video's adaptive controls use Flutter's in-SDK Material widgets.
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

import 'emby.dart';
import 'subtitles.dart';

class PlayerScreen extends StatefulWidget {
  const PlayerScreen({super.key, required this.emby, required this.item});
  final EmbyClient emby;
  final MediaItem item;

  @override
  State<PlayerScreen> createState() => _PlayerScreenState();
}

class _PlayerScreenState extends State<PlayerScreen> {
  final _http = http.Client();
  final _captionFiles = <File>[];
  Player? _player;
  VideoController? _video;
  StreamSubscription<String>? _errors;
  String? _failure;
  bool _opening = true;
  bool _adding = false;
  bool _disposed = false;

  @override
  void initState() {
    super.initState();
    _open();
  }

  Future<void> _open() async {
    try {
      final stream = await widget.emby.stream(widget.item);
      if (!mounted) return;
      MediaKit.ensureInitialized();
      final player = Player();
      _player = player;
      _errors = player.stream.error.listen((_) {
        if (!mounted || _disposed || _adding) return;
        setState(() => _failure = 'mpv 无法播放此视频。请检查服务器和媒体文件。');
      });
      setState(() => _video = VideoController(player));
      await player.open(
        Media(stream.url.toString(), httpHeaders: stream.headers),
      );
    } on VenusException catch (error) {
      if (mounted) setState(() => _failure = error.message);
    } catch (_) {
      if (mounted) setState(() => _failure = '无法启动 mpv 播放器。');
    } finally {
      if (mounted) setState(() => _opening = false);
    }
  }

  Future<void> _retry() async {
    setState(() {
      _opening = true;
      _failure = null;
      _video = null;
    });
    await _closePlayer();
    if (mounted) await _open();
  }

  Future<void> _addSubtitle() async {
    if (_adding) return;
    setState(() => _adding = true);
    try {
      final result = await showDialog<_Selection>(
        context: context,
        builder: (_) => _SubtitleDialog(
          initialQuery: widget.item.subtitleQuery,
          plugins: [XunleiPlugin(_http), SubtitleCatPlugin(_http)],
        ),
      );
      if (result == null || !mounted || _disposed) return;
      final file = await result.plugin.download(result.track);
      if (!mounted || _disposed) {
        await _deleteCaption(file);
        return;
      }
      _captionFiles.add(file);
      await _player!.setSubtitleTrack(
        SubtitleTrack.uri(file.uri.toString(), title: result.track.title),
      );
      if (mounted) _message('已加载字幕 · ${result.plugin.name}');
    } on VenusException catch (error) {
      if (mounted) _message(error.message);
    } catch (_) {
      if (mounted) _message('无法加载字幕。');
    } finally {
      if (mounted) setState(() => _adding = false);
    }
  }

  void _message(String message) => ScaffoldMessenger.of(
    context,
  ).showSnackBar(SnackBar(content: Text(message)));

  Future<void> _deleteCaption(File file) async {
    try {
      await file.delete();
      await file.parent.delete();
    } on FileSystemException {
      // The OS can also reclaim temporary files left after interrupted playback.
    }
  }

  Future<void> _closePlayer() async {
    final errors = _errors;
    final player = _player;
    final files = List.of(_captionFiles);
    _errors = null;
    _player = null;
    _captionFiles.clear();
    try {
      await errors?.cancel();
      await player?.dispose();
    } finally {
      for (final file in files) {
        await _deleteCaption(file);
      }
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _http.close();
    unawaited(_closePlayer());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final controller = _video;
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        title: Text(widget.item.name),
        actions: [
          IconButton(
            tooltip: '在线字幕',
            onPressed: _opening || _adding || _failure != null
                ? null
                : _addSubtitle,
            icon: _adding
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.subtitles_outlined),
          ),
          const SizedBox(width: 8),
        ],
      ),
      body: SafeArea(
        child: Stack(
          fit: StackFit.expand,
          children: [
            if (controller != null)
              Video(controller: controller, controls: AdaptiveVideoControls),
            if (_opening) const Center(child: CircularProgressIndicator()),
            if (_failure case final message?)
              ColoredBox(
                color: const Color(0xdd161824),
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(message, textAlign: TextAlign.center),
                        const SizedBox(height: 16),
                        OutlinedButton(
                          onPressed: _opening || _adding ? null : _retry,
                          child: const Text('重试播放'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Selection {
  const _Selection(this.plugin, this.track);
  final SubtitlePlugin plugin;
  final SubtitleRelease track;
}

class _SubtitleDialog extends StatefulWidget {
  const _SubtitleDialog({required this.initialQuery, required this.plugins});
  final String initialQuery;
  final List<SubtitlePlugin> plugins;

  @override
  State<_SubtitleDialog> createState() => _SubtitleDialogState();
}

class _SubtitleDialogState extends State<_SubtitleDialog> {
  late final _query = TextEditingController(text: widget.initialQuery);
  late SubtitlePlugin _plugin = widget.plugins.first;
  List<SubtitleRelease>? _results;
  SubtitleRelease? _release;
  List<SubtitleRelease>? _tracks;
  Object? _error;
  bool _busy = false;
  int _request = 0;

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  Future<void> _search() async {
    final query = _query.text.trim();
    if (query.isEmpty) {
      setState(() => _error = const VenusException('请输入片名或文件名。'));
      return;
    }
    await _load(null, () => _plugin.search(query));
  }

  Future<void> _load(
    SubtitleRelease? release,
    Future<List<SubtitleRelease>> Function() fetch,
  ) async {
    final request = ++_request;
    setState(() {
      _release = release;
      _tracks = null;
      if (release == null) _results = null;
      _busy = true;
      _error = null;
    });
    try {
      final results = await fetch();
      if (!mounted || request != _request) return;
      setState(() {
        if (release == null) {
          _results = results;
        } else {
          _tracks = results;
        }
      });
    } catch (error) {
      if (mounted && request == _request) setState(() => _error = error);
    } finally {
      if (mounted && request == _request) setState(() => _busy = false);
    }
  }

  void _changeProvider(SubtitlePlugin plugin) {
    if (plugin == _plugin) return;
    _request++;
    setState(() {
      _plugin = plugin;
      _release = null;
      _tracks = null;
      _results = null;
      _error = null;
      _busy = false;
    });
  }

  void _backToResults() {
    _request++;
    setState(() {
      _release = null;
      _tracks = null;
      _error = null;
      _busy = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final tracks = _release != null;
    final displayed = tracks ? _tracks : _results;
    final size = MediaQuery.sizeOf(context);
    return AlertDialog(
      title: Text(tracks ? '选择字幕语言' : '在线字幕'),
      content: SizedBox(
        width: 520,
        height: (size.height * 0.55).clamp(120.0, 480.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (tracks)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: _backToResults,
                  icon: const Icon(Icons.arrow_back),
                  label: const Text('搜索结果'),
                ),
              )
            else ...[
              Wrap(
                spacing: 8,
                children: [
                  for (final plugin in widget.plugins)
                    ChoiceChip(
                      label: Text(plugin.name),
                      selected: _plugin == plugin,
                      onSelected: (_) => _changeProvider(plugin),
                    ),
                ],
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _query,
                decoration: InputDecoration(
                  labelText: '片名或文件名',
                  suffixIcon: IconButton(
                    tooltip: '搜索字幕',
                    onPressed: _busy ? null : _search,
                    icon: const Icon(Icons.search),
                  ),
                ),
                textInputAction: TextInputAction.search,
                onSubmitted: (_) => _search(),
              ),
            ],
            const SizedBox(height: 8),
            Expanded(
              child: _busy
                  ? const Center(child: CircularProgressIndicator())
                  : _error != null
                  ? Center(
                      child: Text(
                        _error is VenusException
                            ? (_error as VenusException).message
                            : '加载字幕列表失败。',
                      ),
                    )
                  : (displayed == null || displayed.isEmpty)
                  ? Center(
                      child: Text(
                        displayed == null ? '搜索字幕以查看结果。' : '没有找到可下载的字幕。',
                      ),
                    )
                  : ListView.builder(
                      itemCount: displayed.length,
                      itemBuilder: (context, index) {
                        final result = displayed[index];
                        return ListTile(
                          contentPadding: EdgeInsets.zero,
                          title: Text(
                            result.title,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                          subtitle: result.languages.isEmpty
                              ? null
                              : Text(result.languages),
                          trailing: Icon(
                            !tracks && _plugin.hasDetailPage
                                ? Icons.chevron_right
                                : Icons.download_outlined,
                          ),
                          onTap: () {
                            if (!tracks && _plugin.hasDetailPage) {
                              _load(result, () => _plugin.tracks(result));
                            } else {
                              Navigator.pop(
                                context,
                                _Selection(_plugin, result),
                              );
                            }
                          },
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('关闭'),
        ),
      ],
    );
  }
}
