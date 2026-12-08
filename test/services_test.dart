import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:venus/emby.dart';
import 'package:venus/library_store.dart';
import 'package:venus/subtitles.dart';

http.Response json(Object data) => http.Response(
  jsonEncode(data),
  200,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

void main() {
  test(
    'Emby preserves a custom path and rejects credentials in the address',
    () {
      expect(EmbyClient.parseAddress('example.test:8096').path, '/emby');
      expect(
        EmbyClient.parseAddress('https://example.test/proxy/emby/').path,
        '/proxy/emby',
      );
      expect(
        () => EmbyClient.parseAddress('https://user@example.test/emby'),
        throwsA(isA<VenusException>()),
      );
    },
  );

  test(
    'Emby authenticates, filters by actor, and builds a direct stream',
    () async {
      final calls = <http.Request>[];
      final emby = EmbyClient(
        EmbyClient.parseAddress('https://emby.example.test/proxy/emby'),
        'mock-device',
        MockClient((request) async {
          calls.add(request);
          return switch (request.url.path) {
            '/proxy/emby/Users/AuthenticateByName' => json({
              'ServerId': 'server',
              'User': {'Id': 'user'},
              'AccessToken': 'mock-token',
            }),
            '/proxy/emby/Items' => json({
              'Items': [
                {'Id': 'movie', 'Type': 'Movie', 'Name': '影片'},
              ],
              'TotalRecordCount': 57,
            }),
            '/proxy/emby/Items/movie/PlaybackInfo' => json({
              'PlaySessionId': 'session',
              'MediaSources': [
                {'Id': 'transcode', 'SupportsTranscoding': true},
                {'Id': 'original', 'SupportsDirectPlay': true},
              ],
            }),
            _ => http.Response('', 404),
          };
        }),
      );
      await emby.login('viewer', 'password');
      final page = await emby.browse(actor: 'actor', search: '影片', start: 48);
      final stream = await emby.stream(page.items.single);

      expect(jsonDecode(calls.first.body), {
        'Username': 'viewer',
        'Pw': 'password',
      });
      expect(calls[1].url.queryParameters, containsPair('PersonIds', 'actor'));
      expect(calls[1].url.queryParameters, containsPair('StartIndex', '48'));
      expect(calls[1].url.queryParameters, containsPair('SearchTerm', '影片'));
      expect(page.total, 57);
      expect(emby.libraryKey, 'server|user');
      expect(stream.url.path, '/proxy/emby/Videos/movie/stream');
      expect(stream.url.queryParameters, {
        'Static': 'true',
        'MediaSourceId': 'original',
        'PlaySessionId': 'session',
      });
      expect(stream.headers['X-Emby-Token'], 'mock-token');
      expect(stream.url.toString(), isNot(contains('mock-token')));
    },
  );

  test(
    'An episode supplies a series and episode number for subtitle search',
    () {
      final episode = MediaItem.fromJson({
        'Id': 'episode',
        'Type': 'Episode',
        'Name': '片段',
        'SeriesName': '节目',
        'ParentIndexNumber': 2,
        'IndexNumber': 9,
      });
      expect(episode.subtitleQuery, '节目 S02E09');
    },
  );

  test('Custom lists serialize with order and Chinese names preserved', () {
    const list = CustomList('id', '周末片单', ['2', '1']);
    final restored = CustomList.fromJson(
      jsonDecode(jsonEncode(list.toJson())) as Json,
    );
    expect(restored.name, list.name);
    expect(restored.itemIds, list.itemIds);
  });

  test(
    'Xunlei searches by keyword and keeps only its subtitle downloads',
    () async {
      final plugin = XunleiPlugin(
        MockClient((request) async {
          expect(request.url.queryParameters['name'], '周末');
          expect(request.headers['X-Emby-Token'], isNull);
          return json({
            'code': 0,
            'data': [
              {
                'name': '周末.srt',
                'url': 'https://subtitle.v.geilijiasu.com/1.srt',
                'languages': ['简体中文'],
              },
              {'url': 'https://example.test/unrelated.srt'},
            ],
          });
        }),
      );
      final result = (await plugin.search('周末')).single;
      expect(result.title, '周末.srt');
      expect(result.languages, '简体中文');
    },
  );

  test(
    'SubtitleCat resolves release and language links using its own host',
    () async {
      final plugin = SubtitleCatPlugin(
        MockClient((request) async {
          if (request.url.path == '/index.php') {
            return http.Response('''
          <a href="subs/1/A%20film.html">A film</a>
          <a href="/subs/1/A%20film.html">Duplicate</a>
          <a href="https://example.test/subs/1/A.html">Unrelated</a>
        ''', 200);
          }
          expect(request.url.path, '/subs/1/A%20film.html');
          return http.Response('''
        <a id="download_zh-CN" href="/subs/2/A-zh-CN.srt">Download</a>
        <a href="https://example.test/subs/2/A.srt">Unrelated</a>
        <button id="fr">Translate</button>
      ''', 200);
        }),
      );
      final release = (await plugin.search('A film')).single;
      final track = (await plugin.tracks(release)).single;
      expect(track.languages, 'zh-CN');
      expect(
        track.url.toString(),
        'https://www.subtitlecat.com/subs/2/A-zh-CN.srt',
      );
    },
  );
}
