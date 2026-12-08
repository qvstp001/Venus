// media_kit_video's adaptive controls use Flutter's in-SDK Material widgets.
// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import 'emby.dart';
import 'library_store.dart';
import 'player.dart';

class SavedLists extends ValueNotifier<List<CustomList>> {
  SavedLists(this.store, this.library, List<CustomList> lists) : super(lists);

  final LibraryStore store;
  final String library;
  bool _saving = false;
  bool _disposed = false;

  Future<void> edit({
    required String name,
    CustomList? list,
    String? itemId,
  }) async {
    final normalized = name.trim();
    if (normalized.isEmpty) throw const VenusException('请输入清单名称。');
    if (value.any(
      (entry) => entry.id != list?.id && entry.name == normalized,
    )) {
      throw const VenusException('这个清单名称已经存在。');
    }
    final current = list == null ? null : _current(list.id);
    final itemIds = {...?current?.itemIds, ?itemId};
    final updated = CustomList(
      current?.id ?? LibraryStore.newId(),
      normalized,
      itemIds.toList(),
    );
    await _save([
      for (final entry in value)
        if (entry.id == list?.id) updated else entry,
      if (list == null) updated,
    ]);
  }

  Future<void> removeItem(String listId, String itemId) async {
    final current = _current(listId);
    await _save([
      for (final entry in value)
        if (entry.id == listId)
          CustomList(current.id, current.name, [
            for (final id in current.itemIds)
              if (id != itemId) id,
          ])
        else
          entry,
    ]);
  }

  Future<void> remove(String listId) =>
      _save(value.where((entry) => entry.id != listId).toList());

  CustomList _current(String id) => value.firstWhere(
    (entry) => entry.id == id,
    orElse: () => throw const VenusException('清单已经删除。'),
  );

  Future<void> _save(List<CustomList> next) async {
    if (_saving) throw const VenusException('正在保存清单，请稍后重试。');
    _saving = true;
    try {
      await store.saveLists(library, next);
      if (!_disposed) value = next;
    } finally {
      _saving = false;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

String errorText(Object? error, {String fallback = '请求失败，请重试。'}) =>
    error is VenusException ? error.message : fallback;

void showMessage(BuildContext context, String message) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
}

Future<String?> _editName(BuildContext context, [String initial = '']) =>
    showDialog<String>(context: context, builder: (_) => _NameDialog(initial));

class _NameDialog extends StatefulWidget {
  const _NameDialog(this.initial);
  final String initial;

  @override
  State<_NameDialog> createState() => _NameDialogState();
}

class _NameDialogState extends State<_NameDialog> {
  late final _name = TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  void _finish() => Navigator.pop(context, _name.text.trim());

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.initial.isEmpty ? '新建清单' : '重命名清单'),
    content: TextField(
      autofocus: true,
      controller: _name,
      maxLength: 60,
      decoration: const InputDecoration(labelText: '清单名称'),
      onSubmitted: (_) => _finish(),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('取消'),
      ),
      FilledButton(onPressed: _finish, child: const Text('保存')),
    ],
  );
}

Future<void> _saveName(
  BuildContext context,
  SavedLists lists, {
  CustomList? list,
  String? itemId,
}) async {
  final name = await _editName(context, list?.name ?? '');
  if (name == null || !context.mounted) return;
  try {
    await lists.edit(name: name, list: list, itemId: itemId);
    if (itemId != null && context.mounted) showMessage(context, '已加入 $name');
  } catch (error) {
    if (context.mounted) {
      showMessage(context, errorText(error, fallback: '无法保存清单。'));
    }
  }
}

class LibraryScreen extends StatefulWidget {
  const LibraryScreen({
    super.key,
    required this.emby,
    required this.lists,
    required this.onDisconnect,
  });

  final EmbyClient emby;
  final SavedLists lists;
  final Future<void> Function() onDisconnect;

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends State<LibraryScreen> {
  final _search = TextEditingController();
  int _destination = 0;
  String _type = '';
  String _query = '';

  static const _types = {
    '': '全部',
    'Movie': '电影',
    'Series': '剧集',
    'BoxSet': '系列合集',
  };

  static const _labels = ['媒体库', '演员', '我的清单'];
  static const _icons = [
    Icons.video_library_outlined,
    Icons.groups_outlined,
    Icons.bookmarks_outlined,
  ];

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _switchTo(int index) {
    if (index == _destination) return;
    _search.clear();
    setState(() {
      _destination = index;
      _query = '';
    });
  }

  void _open(MediaItem item) {
    if (_destination == 1) {
      _openActor(context, widget.emby, widget.lists, item);
    } else {
      _openItem(context, widget.emby, widget.lists, item);
    }
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 720;
    final emby = widget.emby;
    return Scaffold(
      appBar: AppBar(
        title: const Text(
          'Venus',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        actions: [
          IconButton(
            tooltip: '断开 Emby',
            onPressed: widget.onDisconnect,
            icon: const Icon(Icons.logout),
          ),
          const SizedBox(width: 8),
        ],
      ),
      bottomNavigationBar: wide
          ? null
          : NavigationBar(
              selectedIndex: _destination,
              onDestinationSelected: _switchTo,
              destinations: [
                for (var i = 0; i < _labels.length; i++)
                  NavigationDestination(
                    icon: Icon(_icons[i]),
                    label: _labels[i],
                  ),
              ],
            ),
      body: SafeArea(
        child: Row(
          children: [
            if (wide)
              NavigationRail(
                extended: MediaQuery.sizeOf(context).width >= 1040,
                labelType: MediaQuery.sizeOf(context).width >= 1040
                    ? NavigationRailLabelType.none
                    : NavigationRailLabelType.all,
                selectedIndex: _destination,
                onDestinationSelected: _switchTo,
                destinations: [
                  for (var i = 0; i < _labels.length; i++)
                    NavigationRailDestination(
                      icon: Icon(_icons[i]),
                      label: Text(_labels[i]),
                    ),
                ],
              ),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Padding(
                    padding: EdgeInsets.fromLTRB(
                      wide ? 28 : 16,
                      18,
                      wide ? 28 : 16,
                      14,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                _labels[_destination],
                                style: Theme.of(
                                  context,
                                ).textTheme.headlineMedium,
                              ),
                            ),
                            if (_destination == 2)
                              FilledButton.icon(
                                onPressed: () =>
                                    _saveName(context, widget.lists),
                                icon: const Icon(Icons.add),
                                label: const Text('新建清单'),
                              ),
                          ],
                        ),
                        if (_destination != 2) ...[
                          const SizedBox(height: 16),
                          ConstrainedBox(
                            constraints: const BoxConstraints(maxWidth: 520),
                            child: TextField(
                              controller: _search,
                              textInputAction: TextInputAction.search,
                              onSubmitted: (value) =>
                                  setState(() => _query = value.trim()),
                              decoration: InputDecoration(
                                labelText: _destination == 1 ? '搜索演员' : '搜索片名',
                                prefixIcon: IconButton(
                                  tooltip: '搜索',
                                  onPressed: () => setState(
                                    () => _query = _search.text.trim(),
                                  ),
                                  icon: const Icon(Icons.search),
                                ),
                                suffixIcon: IconButton(
                                  tooltip: '清除搜索',
                                  onPressed: () {
                                    _search.clear();
                                    setState(() => _query = '');
                                  },
                                  icon: const Icon(Icons.close),
                                ),
                              ),
                            ),
                          ),
                        ],
                        if (_destination == 0) ...[
                          const SizedBox(height: 12),
                          Wrap(
                            spacing: 8,
                            children: [
                              for (final entry in _types.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: _type == entry.key,
                                  onSelected: (_) =>
                                      setState(() => _type = entry.key),
                                ),
                            ],
                          ),
                        ],
                      ],
                    ),
                  ),
                  Expanded(
                    child: switch (_destination) {
                      2 => _ListIndex(emby: emby, lists: widget.lists),
                      1 => _PagedGrid(
                        key: ValueKey(('people', _query)),
                        emby: emby,
                        load: (start) => emby.people(_query, start: start),
                        onOpen: _open,
                      ),
                      _ => _PagedGrid(
                        key: ValueKey(('media', _type, _query)),
                        emby: emby,
                        load: (start) => emby.browse(
                          types: _type.isEmpty ? 'Movie,Series,BoxSet' : _type,
                          search: _query,
                          start: start,
                        ),
                        onOpen: _open,
                      ),
                    },
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

void _openItem(
  BuildContext context,
  EmbyClient emby,
  SavedLists lists,
  MediaItem item,
) {
  Navigator.push<void>(
    context,
    MaterialPageRoute(
      builder: (_) => _ItemScreen(emby: emby, lists: lists, item: item),
    ),
  );
}

void _openActor(
  BuildContext context,
  EmbyClient emby,
  SavedLists lists,
  MediaItem actor,
) {
  Navigator.push<void>(
    context,
    MaterialPageRoute(
      builder: (context) => Scaffold(
        appBar: AppBar(title: Text(actor.name)),
        body: SafeArea(
          child: _PagedGrid(
            emby: emby,
            load: (start) => emby.browse(
              actor: actor.id,
              types: 'Movie,Series',
              start: start,
            ),
            onOpen: (item) => _openItem(context, emby, lists, item),
          ),
        ),
      ),
    ),
  );
}

typedef _PageLoader = Future<MediaPage> Function(int start);

class _PagedGrid extends StatefulWidget {
  const _PagedGrid({
    super.key,
    required this.emby,
    required this.load,
    required this.onOpen,
  });
  final EmbyClient emby;
  final _PageLoader load;
  final ValueChanged<MediaItem> onOpen;

  @override
  State<_PagedGrid> createState() => _PagedGridState();
}

class _PagedGridState extends State<_PagedGrid> {
  final _items = <MediaItem>[];
  final _ids = <String>{};
  int _start = 0;
  bool _busy = true;
  bool _more = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final page = await widget.load(_start);
      if (!mounted) return;
      setState(() {
        _start += page.received;
        _more =
            page.received > 0 &&
            (page.total == null ? page.received >= 48 : _start < page.total!);
        _items.addAll(page.items.where((item) => _ids.add(item.id)));
      });
    } catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _loadNext() {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    _load();
  }

  @override
  Widget build(BuildContext context) {
    if (_items.isEmpty) {
      if (_busy) return const Center(child: CircularProgressIndicator());
      if (_error case final error?) {
        return _Feedback(message: errorText(error), retry: _loadNext);
      }
      if (!_more) return const _Feedback(message: '没有找到媒体。');
    }
    return CustomScrollView(
      slivers: [
        SliverPadding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          sliver: SliverGrid.builder(
            gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
              maxCrossAxisExtent: 192,
              childAspectRatio: 0.57,
              crossAxisSpacing: 12,
              mainAxisSpacing: 12,
            ),
            itemCount: _items.length,
            itemBuilder: (context, index) => _MediaTile(
              widget.emby,
              _items[index],
              () => widget.onOpen(_items[index]),
            ),
          ),
        ),
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Center(
              child: _busy
                  ? const CircularProgressIndicator()
                  : _error != null
                  ? OutlinedButton(
                      onPressed: _loadNext,
                      child: Text('${errorText(_error)} 重试'),
                    )
                  : _more
                  ? OutlinedButton(
                      onPressed: _loadNext,
                      child: const Text('加载更多'),
                    )
                  : null,
            ),
          ),
        ),
      ],
    );
  }
}

class _Feedback extends StatelessWidget {
  const _Feedback({required this.message, this.retry});
  final String message;
  final VoidCallback? retry;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(message, textAlign: TextAlign.center),
          if (retry != null) ...[
            const SizedBox(height: 12),
            OutlinedButton(onPressed: retry, child: const Text('重试')),
          ],
        ],
      ),
    ),
  );
}

class _Poster extends StatelessWidget {
  const _Poster(this.emby, this.item);
  final EmbyClient emby;
  final MediaItem item;

  @override
  Widget build(BuildContext context) {
    final uri = emby.image(item);
    final theme = Theme.of(context).colorScheme;
    final placeholder = ColoredBox(
      color: theme.surfaceContainerHighest,
      child: Center(
        child: Icon(
          item.type == 'Person' ? Icons.person_outline : Icons.movie_outlined,
          size: 32,
          color: theme.onSurfaceVariant,
        ),
      ),
    );
    if (uri == null) return placeholder;
    return Image.network(
      uri.toString(),
      headers: emby.headers,
      fit: BoxFit.cover,
      width: double.infinity,
      height: double.infinity,
      errorBuilder: (_, _, _) => placeholder,
    );
  }
}

class _MediaTile extends StatelessWidget {
  const _MediaTile(this.emby, this.item, this.onTap);
  final EmbyClient emby;
  final MediaItem item;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Card(
    margin: EdgeInsets.zero,
    clipBehavior: Clip.antiAlias,
    child: InkWell(
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(child: _Poster(emby, item)),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(item.name, overflow: TextOverflow.ellipsis, maxLines: 1),
                Text(
                  item.episodeCode ?? [item.kind, ?item.year].join(' · '),
                  overflow: TextOverflow.ellipsis,
                  maxLines: 1,
                  style: Theme.of(context).textTheme.labelSmall,
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
}

class _ItemScreen extends StatefulWidget {
  const _ItemScreen({
    required this.emby,
    required this.lists,
    required this.item,
  });
  final EmbyClient emby;
  final SavedLists lists;
  final MediaItem item;

  @override
  State<_ItemScreen> createState() => _ItemScreenState();
}

class _ItemScreenState extends State<_ItemScreen> {
  late Future<MediaItem> _details = widget.emby.details(widget.item.id);

  Future<void> _add(MediaItem item) async {
    final lists = widget.lists;
    final choice = await showDialog<String>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('加入清单'),
        children: [
          for (final list in lists.value)
            SimpleDialogOption(
              onPressed: list.itemIds.contains(item.id)
                  ? null
                  : () => Navigator.pop(context, list.id),
              child: Row(
                children: [
                  Expanded(child: Text(list.name)),
                  if (list.itemIds.contains(item.id))
                    const Icon(Icons.check, size: 18),
                ],
              ),
            ),
          SimpleDialogOption(
            onPressed: () => Navigator.pop(context, ''),
            child: const Text('新建清单'),
          ),
        ],
      ),
    );
    if (!mounted || choice == null) return;
    if (choice.isEmpty) {
      await _saveName(context, lists, itemId: item.id);
      return;
    }
    try {
      final list = lists._current(choice);
      await lists.edit(name: list.name, list: list, itemId: item.id);
      if (mounted) showMessage(context, '已加入 ${list.name}');
    } catch (error) {
      if (mounted) showMessage(context, errorText(error, fallback: '无法保存清单。'));
    }
  }

  void _openContents(MediaItem item) {
    Navigator.push<void>(
      context,
      MaterialPageRoute(
        builder: (_) =>
            _ContentsScreen(emby: widget.emby, lists: widget.lists, item: item),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(widget.item.name)),
    body: SafeArea(
      child: FutureBuilder<MediaItem>(
        future: _details,
        builder: (context, snapshot) {
          final item = snapshot.data ?? widget.item;
          final theme = Theme.of(context);
          final colors = theme.colorScheme;
          final series = item.type == 'Series';
          final collection = item.type == 'BoxSet';
          return ListView(
            padding: const EdgeInsets.fromLTRB(20, 12, 20, 32),
            children: [
              DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: [
                      colors.primaryContainer.withValues(alpha: 0.75),
                      colors.surfaceContainer,
                    ],
                  ),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Row(
                    children: [
                      SizedBox(
                        height: 138,
                        width: 92,
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(10),
                          child: _Poster(widget.emby, item),
                        ),
                      ),
                      const SizedBox(width: 18),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              item.name,
                              style: theme.textTheme.headlineSmall,
                              maxLines: 3,
                              overflow: TextOverflow.ellipsis,
                            ),
                            const SizedBox(height: 8),
                            Text(
                              [
                                item.kind,
                                ?item.year,
                                ?item.episodeCode,
                              ].join(' · '),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  if (item.playable)
                    FilledButton.icon(
                      onPressed: () => Navigator.push<void>(
                        context,
                        MaterialPageRoute(
                          builder: (_) =>
                              PlayerScreen(emby: widget.emby, item: item),
                        ),
                      ),
                      icon: const Icon(Icons.play_arrow),
                      label: const Text('播放'),
                    ),
                  if (series || collection)
                    FilledButton.icon(
                      onPressed: () => _openContents(item),
                      icon: const Icon(Icons.video_library_outlined),
                      label: Text(series ? '查看分集' : '查看合集'),
                    ),
                  OutlinedButton.icon(
                    onPressed: () => _add(item),
                    icon: const Icon(Icons.bookmark_add_outlined),
                    label: const Text('加入清单'),
                  ),
                ],
              ),
              if (snapshot.connectionState == ConnectionState.waiting)
                const Padding(
                  padding: EdgeInsets.only(top: 16),
                  child: LinearProgressIndicator(),
                ),
              if (snapshot.hasError)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(errorText(snapshot.error)),
                  trailing: TextButton(
                    onPressed: () =>
                        setState(() => _details = widget.emby.details(item.id)),
                    child: const Text('重试'),
                  ),
                ),
              if (item.overview?.trim() case final String overview
                  when overview.isNotEmpty) ...[
                const SizedBox(height: 24),
                Text('简介', style: theme.textTheme.titleLarge),
                const SizedBox(height: 8),
                Text(overview),
              ],
              if (item.actors.isNotEmpty) ...[
                const SizedBox(height: 24),
                Text('演员', style: theme.textTheme.titleLarge),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: [
                    for (final actor in item.actors)
                      ActionChip(
                        label: Text(actor.name),
                        onPressed: () => _openActor(
                          context,
                          widget.emby,
                          widget.lists,
                          actor,
                        ),
                      ),
                  ],
                ),
              ],
            ],
          );
        },
      ),
    ),
  );
}

class _ContentsScreen extends StatefulWidget {
  const _ContentsScreen({
    required this.emby,
    required this.lists,
    required this.item,
  });
  final EmbyClient emby;
  final SavedLists lists;
  final MediaItem item;

  @override
  State<_ContentsScreen> createState() => _ContentsScreenState();
}

class _ContentsScreenState extends State<_ContentsScreen> {
  late Future<List<MediaItem>> _seasons = widget.emby.seasons(widget.item.id);
  String? _season;

  @override
  Widget build(BuildContext context) {
    final series = widget.item.type == 'Series';
    return Scaffold(
      appBar: AppBar(title: Text(widget.item.name)),
      body: SafeArea(
        child: Column(
          children: [
            if (series)
              FutureBuilder<List<MediaItem>>(
                future: _seasons,
                builder: (context, snapshot) {
                  if (snapshot.hasError) {
                    return TextButton(
                      onPressed: () => setState(
                        () => _seasons = widget.emby.seasons(widget.item.id),
                      ),
                      child: const Text('重新加载季度筛选'),
                    );
                  }
                  final seasons = snapshot.data ?? [];
                  if (seasons.isEmpty) return const SizedBox.shrink();
                  return Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                    child: DropdownButton<String>(
                      isExpanded: true,
                      value: _season ?? '',
                      onChanged: (entry) =>
                          setState(() => _season = entry == '' ? null : entry),
                      items: [
                        const DropdownMenuItem(value: '', child: Text('全部季度')),
                        for (final season in seasons)
                          DropdownMenuItem(
                            value: season.id,
                            child: Text(season.name),
                          ),
                      ],
                    ),
                  );
                },
              ),
            Expanded(
              child: _PagedGrid(
                key: ValueKey(_season),
                emby: widget.emby,
                load: (start) => series
                    ? widget.emby.episodes(
                        widget.item.id,
                        start: start,
                        season: _season,
                      )
                    : widget.emby.browse(
                        parent: widget.item.id,
                        types: 'Movie,Series,Video',
                        start: start,
                      ),
                onOpen: (item) =>
                    _openItem(context, widget.emby, widget.lists, item),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ListIndex extends StatelessWidget {
  const _ListIndex({required this.emby, required this.lists});
  final EmbyClient emby;
  final SavedLists lists;

  Future<void> _delete(BuildContext context, CustomList list) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('删除清单'),
        content: Text('删除「${list.name}」？'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('删除'),
          ),
        ],
      ),
    );
    if (confirmed != true || !context.mounted) return;
    try {
      await lists.remove(list.id);
    } catch (error) {
      if (context.mounted) {
        showMessage(context, errorText(error, fallback: '无法删除清单。'));
      }
    }
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
    valueListenable: lists,
    builder: (context, entries, _) {
      if (entries.isEmpty) {
        return const _Feedback(message: '还没有清单。可从媒体详情页加入影片或剧集。');
      }
      return ListView.separated(
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
        itemCount: entries.length,
        separatorBuilder: (_, _) => const SizedBox(height: 8),
        itemBuilder: (context, index) {
          final list = entries[index];
          return Card(
            margin: EdgeInsets.zero,
            child: ListTile(
              leading: const Icon(Icons.bookmark_outline),
              title: Text(list.name),
              subtitle: Text('${list.itemIds.length} 项'),
              onTap: () => Navigator.push<void>(
                context,
                MaterialPageRoute(
                  builder: (_) =>
                      _ListScreen(emby: emby, lists: lists, listId: list.id),
                ),
              ),
              trailing: PopupMenuButton<String>(
                tooltip: '清单操作',
                onSelected: (action) {
                  if (action == 'rename') {
                    _saveName(context, lists, list: list);
                  } else {
                    _delete(context, list);
                  }
                },
                itemBuilder: (_) => const [
                  PopupMenuItem(value: 'rename', child: Text('重命名')),
                  PopupMenuItem(value: 'delete', child: Text('删除')),
                ],
              ),
            ),
          );
        },
      );
    },
  );
}

class _ListScreen extends StatelessWidget {
  const _ListScreen({
    required this.emby,
    required this.lists,
    required this.listId,
  });
  final EmbyClient emby;
  final SavedLists lists;
  final String listId;

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
    valueListenable: lists,
    builder: (context, entries, _) {
      final entry = entries.where((list) => list.id == listId).firstOrNull;
      return Scaffold(
        appBar: AppBar(title: Text(entry?.name ?? '清单')),
        body: SafeArea(
          child: entry == null || entry.itemIds.isEmpty
              ? const _Feedback(message: '这个清单没有媒体。')
              : _ListItems(
                  key: ValueKey(entry.itemIds.join(',')),
                  emby: emby,
                  lists: lists,
                  list: entry,
                ),
        ),
      );
    },
  );
}

class _ListItems extends StatefulWidget {
  const _ListItems({
    super.key,
    required this.emby,
    required this.lists,
    required this.list,
  });
  final EmbyClient emby;
  final SavedLists lists;
  final CustomList list;

  @override
  State<_ListItems> createState() => _ListItemsState();
}

class _ListItemsState extends State<_ListItems> {
  late Future<Map<String, MediaItem>> _items = _fetch();

  Future<Map<String, MediaItem>> _fetch() async {
    final found = <String, MediaItem>{};
    final ids = widget.list.itemIds;
    for (var index = 0; index < ids.length; index += 48) {
      final batch = await widget.emby.byIds(ids.skip(index).take(48).toList());
      found.addEntries(batch.map((item) => MapEntry(item.id, item)));
    }
    return found;
  }

  Future<void> _remove(String id) async {
    try {
      await widget.lists.removeItem(widget.list.id, id);
    } catch (error) {
      if (mounted) showMessage(context, errorText(error, fallback: '无法移除媒体。'));
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder(
    future: _items,
    builder: (context, snapshot) {
      if (snapshot.hasError) {
        return _Feedback(
          message: errorText(snapshot.error),
          retry: () => setState(() => _items = _fetch()),
        );
      }
      final entries = snapshot.data;
      if (entries == null) {
        return const Center(child: CircularProgressIndicator());
      }
      return ListView.builder(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        itemCount: widget.list.itemIds.length,
        itemBuilder: (context, index) {
          final id = widget.list.itemIds[index];
          final item = entries[id];
          return ListTile(
            leading: const Icon(Icons.movie_outlined),
            title: Text(item?.name ?? '媒体已不可用'),
            subtitle: item == null ? null : Text(item.kind),
            onTap: item == null
                ? null
                : () => _openItem(context, widget.emby, widget.lists, item),
            trailing: IconButton(
              tooltip: '移出清单',
              onPressed: () => _remove(id),
              icon: const Icon(Icons.remove_circle_outline),
            ),
          );
        },
      );
    },
  );
}
