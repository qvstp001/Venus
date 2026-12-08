import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:html/parser.dart' as html;
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

import 'emby.dart';

class SubtitleRelease {
  const SubtitleRelease(this.title, this.url, {this.languages = ''});
  final String title, languages;
  final Uri url;
}

abstract class SubtitlePlugin {
  SubtitlePlugin(this.client);

  final http.Client client;
  String get name;
  bool get hasDetailPage => false;

  Future<List<SubtitleRelease>> search(String query);

  Future<List<SubtitleRelease>> tracks(SubtitleRelease release) async => [
    release,
  ];

  bool allowsDownload(Uri url);

  Future<File> download(SubtitleRelease track) async {
    final extension = track.url.pathSegments.lastOrNull
        ?.split('.')
        .last
        .toLowerCase();
    if (!allowsDownload(track.url) ||
        !const {'srt', 'ass', 'ssa', 'vtt'}.contains(extension)) {
      throw const VenusException('字幕链接或格式不受支持。');
    }
    final bytes = await get(track.url, rejectHtml: true);
    if (bytes.isEmpty) throw const VenusException('字幕文件为空。');
    final cache = await getTemporaryDirectory();
    final session = await cache.createTemp('venus-subtitle-');
    try {
      return await File(
        '${session.path}/subtitle.$extension',
      ).writeAsBytes(bytes, flush: true);
    } catch (_) {
      await session.delete(recursive: true);
      rethrow;
    }
  }

  Future<Uint8List> get(Uri url, {bool rejectHtml = false}) async {
    const maxBytes = 3 * 1024 * 1024;
    try {
      final request = http.Request('GET', url)
        ..followRedirects = false
        ..headers['User-Agent'] = 'Venus/0.1.0';
      final response = await client
          .send(request)
          .timeout(const Duration(seconds: 15));
      if (response.statusCode != 200) {
        await response.stream.listen(null).cancel();
        throw VenusException('$name 暂不可用（HTTP ${response.statusCode}）。');
      }
      if (rejectHtml &&
          (response.headers['content-type'] ?? '').contains('text/html')) {
        await response.stream.listen(null).cancel();
        throw VenusException('$name 返回了网页，无法加载为字幕。');
      }
      return await _readLimited(
        response.stream,
        maxBytes,
      ).timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw VenusException('$name 请求超时。');
    } on http.ClientException {
      throw VenusException('无法连接 $name。');
    }
  }

  Future<Uint8List> _readLimited(
    Stream<List<int>> response,
    int maxBytes,
  ) async {
    final bytes = BytesBuilder(copy: false);
    await for (final chunk in response.timeout(const Duration(seconds: 15))) {
      if (bytes.length + chunk.length > maxBytes) {
        throw VenusException('$name 的响应超过大小限制。');
      }
      bytes.add(chunk);
    }
    return bytes.takeBytes();
  }

  bool onHost(Uri url, String host) =>
      url.scheme == 'https' &&
      url.host == host &&
      url.port == 443 &&
      url.userInfo.isEmpty;
}

class XunleiPlugin extends SubtitlePlugin {
  XunleiPlugin(super.client);

  @override
  String get name => '迅雷';

  @override
  bool allowsDownload(Uri url) => onHost(url, 'subtitle.v.geilijiasu.com');

  @override
  Future<List<SubtitleRelease>> search(String query) async {
    final endpoint = Uri.https(
      'api-shoulei-ssl.xunlei.com',
      '/oracle/subtitle',
      {'name': query},
    );
    try {
      final data = jsonDecode(utf8.decode(await get(endpoint)));
      if (data is! Json || data['code'] != 0) {
        throw const VenusException('迅雷未能完成搜索。');
      }
      final seen = <Uri>{};
      return [
        for (final item in objects(data['data']))
          if (Uri.tryParse(item['url']?.toString() ?? '') case final url?)
            if (allowsDownload(url) && seen.add(url))
              SubtitleRelease(
                item['name']?.toString() ?? url.pathSegments.last,
                url,
                languages: item['languages'] is List
                    ? (item['languages'] as List).join(' · ')
                    : '',
              ),
      ].take(50).toList();
    } on FormatException {
      throw const VenusException('迅雷返回了无法识别的数据。');
    }
  }
}

class SubtitleCatPlugin extends SubtitlePlugin {
  SubtitleCatPlugin(super.client);

  static final _site = Uri.https('www.subtitlecat.com');
  static final _releasePath = RegExp(
    r'^/subs/\d+/[^/]+\.html$',
    caseSensitive: false,
  );
  static final _trackPath = RegExp(
    r'^/subs/\d+/[^/]+\.srt$',
    caseSensitive: false,
  );

  @override
  String get name => 'SubtitleCat';

  @override
  bool get hasDetailPage => true;

  @override
  bool allowsDownload(Uri url) =>
      onHost(url, _site.host) && _trackPath.hasMatch(url.path);

  @override
  Future<List<SubtitleRelease>> search(String query) async {
    final url = _site.replace(
      path: '/index.php',
      queryParameters: {'search': query},
    );
    return _links(
      url,
      _releasePath,
    ).then((results) => results.take(30).toList());
  }

  @override
  Future<List<SubtitleRelease>> tracks(SubtitleRelease release) async {
    if (!onHost(release.url, _site.host) ||
        !_releasePath.hasMatch(release.url.path)) {
      throw const VenusException('SubtitleCat 详情链接无效。');
    }
    return _links(release.url, _trackPath, downloads: true);
  }

  Future<List<SubtitleRelease>> _links(
    Uri page,
    RegExp path, {
    bool downloads = false,
  }) async {
    final body = utf8.decode(await get(page), allowMalformed: true);
    final document = html.parse(body);
    final seen = <Uri>{};
    return [
      for (final anchor in document.querySelectorAll('a[href]'))
        if (page.resolveUri(Uri.tryParse(anchor.attributes['href']!) ?? Uri())
            case final url)
          if (onHost(url, _site.host) &&
              path.hasMatch(url.path) &&
              seen.add(url))
            SubtitleRelease(
              downloads || anchor.text.trim().isEmpty
                  ? url.pathSegments.last
                  : anchor.text.trim(),
              url,
              languages: downloads
                  ? (anchor.id.startsWith('download_')
                        ? anchor.id.substring(9)
                        : '')
                  : '',
            ),
    ];
  }
}
