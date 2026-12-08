import 'dart:convert';

// The production app uses Flutter's in-SDK Material widgets.
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:venus/emby.dart';
import 'package:venus/library.dart';
import 'package:venus/library_store.dart';

void main() {
  for (final width in [360.0, 1200.0]) {
    testWidgets('Media browsing and actor filtering at width $width', (
      tester,
    ) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = Size(width, 800);
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      const movie = {'Id': 'film', 'Type': 'Movie', 'Name': '星空'};
      String? actorFilter;
      final httpClient = MockClient((request) async {
        final path = request.url.path;
        final Json response;
        if (path.endsWith('AuthenticateByName')) {
          response = {
            'User': {'Id': 'user'},
            'AccessToken': 'token',
          };
        } else if (path.endsWith('/Items/film')) {
          response = {
            ...movie,
            'People': [
              {'Id': 'actor-id', 'Type': 'Actor', 'Name': '林青'},
            ],
          };
        } else {
          actorFilter = request.url.queryParameters['PersonIds'];
          response = {
            'Items': [movie],
            'TotalRecordCount': 1,
          };
        }
        return http.Response(
          jsonEncode(response),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      });
      final emby = EmbyClient(
        EmbyClient.parseAddress('https://example.test'),
        'device',
        httpClient,
      );
      await emby.login('user', '');
      final lists = SavedLists(LibraryStore(), emby.libraryKey, []);
      addTearDown(httpClient.close);
      addTearDown(lists.dispose);

      await tester.pumpWidget(
        MaterialApp(
          home: LibraryScreen(
            emby: emby,
            lists: lists,
            onDisconnect: () async {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.byType(width < 720 ? NavigationBar : NavigationRail),
        findsOneWidget,
      );
      expect(find.text('系列合集'), findsOneWidget);
      await tester.tap(find.text('星空'));
      await tester.pumpAndSettle();
      expect(find.text('播放'), findsOneWidget);
      expect(find.text('加入清单'), findsOneWidget);
      await tester.tap(find.text('林青'));
      await tester.pumpAndSettle();
      expect(actorFilter, 'actor-id');
      expect(find.text('星空'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
