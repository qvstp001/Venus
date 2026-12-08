import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

typedef Json = Map<String, dynamic>;

List<Json> objects(Object? value) =>
    value is List ? value.whereType<Json>().toList() : [];

class VenusException implements Exception {
  const VenusException(this.message);
  final String message;

  @override
  String toString() => message;
}

class MediaItem {
  MediaItem.fromJson(Json json)
    : id = json['Id']?.toString() ?? '',
      name = json['Name'] as String? ?? '',
      type = json['Type'] as String? ?? '',
      overview = json['Overview'] as String?,
      year = (json['ProductionYear'] as num?)?.toInt(),
      season = (json['ParentIndexNumber'] as num?)?.toInt(),
      episode = (json['IndexNumber'] as num?)?.toInt(),
      series = json['SeriesName'] as String?,
      imageId = json['PrimaryImageItemId']?.toString(),
      imageTag =
          json['PrimaryImageTag'] as String? ??
          (json['ImageTags'] as Json?)?['Primary'] as String?,
      actors = objects(json['People'])
          .where((person) => person['Type'] == 'Actor')
          .map(MediaItem.fromJson)
          .where((person) => person.id.isNotEmpty && person.name.isNotEmpty)
          .toList();

  final String id, name, type;
  final String? overview, series, imageId, imageTag;
  final int? year, season, episode;
  final List<MediaItem> actors;

  bool get playable => type == 'Movie' || type == 'Episode' || type == 'Video';

  String get kind => switch (type) {
    'Movie' => '电影',
    'Series' => '剧集',
    'BoxSet' => '系列合集',
    'Episode' => '单集',
    'Person' => '演员',
    _ => '视频',
  };

  String? get episodeCode {
    if (season == null || episode == null) return null;
    return 'S${season.toString().padLeft(2, '0')}E${episode.toString().padLeft(2, '0')}';
  }

  String get subtitleQuery =>
      series != null && episodeCode != null ? '$series $episodeCode' : name;
}

class MediaPage {
  MediaPage.fromJson(Json json)
    : items = objects(
        json['Items'],
      ).map(MediaItem.fromJson).where((item) => item.id.isNotEmpty).toList(),
      total = (json['TotalRecordCount'] as num?)?.toInt(),
      received = objects(json['Items']).length;

  final List<MediaItem> items;
  final int? total;
  final int received;
}

class EmbyStream {
  const EmbyStream(this.url, this.headers);
  final Uri url;
  final Map<String, String> headers;
}

class EmbyClient {
  EmbyClient(this.base, this.deviceId, this.httpClient);

  final Uri base;
  final String deviceId;
  final http.Client httpClient;
  String? _token;
  String _user = '';
  String? _server;

  static Uri parseAddress(String input) {
    final trimmed = input.trim();
    final address = Uri.tryParse(
      trimmed.contains('://') ? trimmed : 'http://$trimmed',
    );
    if (address == null ||
        !['http', 'https'].contains(address.scheme) ||
        address.host.isEmpty ||
        address.userInfo.isNotEmpty ||
        address.hasQuery ||
        address.hasFragment) {
      throw const VenusException('请输入有效的 Emby 地址。');
    }
    final prefix = address.path.replaceFirst(RegExp(r'/+$'), '');
    return address.replace(path: prefix.isEmpty ? '/emby' : prefix);
  }

  String get libraryKey => '${_server ?? base.toString()}|$_user';

  Map<String, String> get headers => {
    'Authorization':
        'Emby Client="Venus", Device="Venus", '
        'DeviceId="$deviceId", Version="0.1.0"'
        '${_user.isEmpty ? '' : ', UserId="$_user"'}',
    'X-Emby-Token': ?_token,
  };

  Uri endpoint(List<String> parts, [Map<String, String>? query]) =>
      base.replace(
        pathSegments: [...base.pathSegments, ...parts],
        queryParameters: query,
      );

  Future<void> login(String username, String password) async {
    final payload = await _request(
      ['Users', 'AuthenticateByName'],
      body: {'Username': username, 'Pw': password},
    );
    final token = payload['AccessToken'] as String?;
    final user = (payload['User'] as Json?)?['Id']?.toString();
    if (token == null || token.isEmpty || user == null || user.isEmpty) {
      throw const VenusException('Emby 未返回有效的登录信息。');
    }
    _token = token;
    _user = user;
    _server = payload['ServerId']?.toString();
  }

  Future<void> logout() async {
    try {
      await _request(['Sessions', 'Logout'], body: const {});
    } on VenusException {
      // An unavailable server must not prevent local sign-out.
    } finally {
      _token = null;
    }
  }

  Future<MediaPage> browse({
    String types = 'Movie,Series,BoxSet',
    String search = '',
    String? actor,
    String? parent,
    int start = 0,
    int limit = 48,
  }) async => MediaPage.fromJson(
    await _request(
      ['Items'],
      query: {
        'UserId': _user,
        'Recursive': 'true',
        'IncludeItemTypes': types,
        'SortBy': 'SortName',
        'Fields': 'Overview,PrimaryImageAspectRatio',
        'GroupItemsIntoCollections': 'false',
        'StartIndex': '$start',
        'Limit': '$limit',
        if (search.trim().isNotEmpty) 'SearchTerm': search.trim(),
        'PersonIds': ?actor,
        'ParentId': ?parent,
      },
    ),
  );

  Future<MediaPage> people(String search, {int start = 0}) async =>
      MediaPage.fromJson(
        await _request(
          ['Persons'],
          query: {
            'UserId': _user,
            'PersonTypes': 'Actor',
            'SortBy': 'SortName',
            'StartIndex': '$start',
            'Limit': '48',
            if (search.trim().isNotEmpty) 'SearchTerm': search.trim(),
          },
        ),
      );

  Future<MediaPage> episodes(
    String id, {
    int start = 0,
    String? season,
  }) async => MediaPage.fromJson(
    await _request(
      ['Shows', id, 'Episodes'],
      query: {
        'UserId': _user,
        'StartIndex': '$start',
        'Limit': '48',
        'SeasonId': ?season,
      },
    ),
  );

  Future<List<MediaItem>> seasons(String id) async => MediaPage.fromJson(
    await _request(['Shows', id, 'Seasons'], query: {'UserId': _user}),
  ).items;

  Future<MediaItem> details(String id) async =>
      MediaItem.fromJson(await _request(['Users', _user, 'Items', id]));

  Future<List<MediaItem>> byIds(List<String> ids) async {
    if (ids.isEmpty) return [];
    final page = MediaPage.fromJson(
      await _request(
        ['Items'],
        query: {
          'UserId': _user,
          'Ids': ids.join(','),
          'Limit': '${ids.length}',
          'ImageTypeLimit': '1',
        },
      ),
    );
    final found = {for (final item in page.items) item.id: item};
    return [for (final id in ids) ?found[id]];
  }

  Uri? image(MediaItem item, {int width = 360}) {
    final tag = item.imageTag;
    if (tag == null || tag.isEmpty) return null;
    return endpoint(
      ['Items', item.imageId ?? item.id, 'Images', 'Primary'],
      {'tag': tag, 'maxWidth': '$width', 'quality': '90'},
    );
  }

  Future<EmbyStream> stream(MediaItem item) async {
    final info = await _request(
      ['Items', item.id, 'PlaybackInfo'],
      query: {'UserId': _user},
      body: {
        'UserId': _user,
        'EnableDirectPlay': true,
        'EnableDirectStream': true,
        'EnableTranscoding': false,
      },
    );
    for (final source in objects(info['MediaSources'])) {
      final id = source['Id']?.toString();
      if (id == null ||
          id.isEmpty ||
          (source['SupportsDirectPlay'] != true &&
              source['SupportsDirectStream'] != true)) {
        continue;
      }
      return EmbyStream(
        endpoint(
          ['Videos', item.id, 'stream'],
          {
            'Static': 'true',
            'MediaSourceId': id,
            if (info['PlaySessionId'] case final String session)
              'PlaySessionId': session,
          },
        ),
        headers,
      );
    }
    throw const VenusException('此媒体没有可直连的播放源。');
  }

  Future<Json> _request(
    List<String> path, {
    Map<String, String>? query,
    Json? body,
  }) async {
    try {
      final request =
          http.Request(body == null ? 'GET' : 'POST', endpoint(path, query))
            ..followRedirects = false
            ..headers.addAll({...headers, 'Accept': 'application/json'});
      if (body != null) {
        request.headers['Content-Type'] = 'application/json';
        request.body = jsonEncode(body);
      }
      final response = await http.Response.fromStream(
        await httpClient.send(request).timeout(const Duration(seconds: 20)),
      ).timeout(const Duration(seconds: 20));
      if (response.statusCode == 401 || response.statusCode == 403) {
        throw const VenusException('Emby 拒绝访问，请检查账号、密码或播放权限。');
      }
      if (response.statusCode >= 300 && response.statusCode < 400) {
        throw const VenusException('Emby 地址发生重定向，请填写最终访问地址。');
      }
      if (response.statusCode == 204) return {};
      if (response.statusCode != 200) {
        throw VenusException('Emby 请求失败（HTTP ${response.statusCode}）。');
      }
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is! Json) throw const FormatException();
      return data;
    } on TimeoutException {
      throw const VenusException('连接 Emby 超时。');
    } on http.ClientException {
      throw const VenusException('无法连接 Emby，请检查地址和网络。');
    } on FormatException {
      throw const VenusException('Emby 返回了无法识别的数据，请检查服务器地址。');
    }
  }
}
