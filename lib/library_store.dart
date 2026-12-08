import 'dart:convert';
import 'dart:math';

import 'package:shared_preferences/shared_preferences.dart';

import 'emby.dart';

class CustomList {
  const CustomList(this.id, this.name, this.itemIds);

  factory CustomList.fromJson(Json json) => CustomList(
    json['id'] as String,
    json['name'] as String,
    List<String>.unmodifiable((json['items'] as List).whereType<String>()),
  );

  final String id, name;
  final List<String> itemIds;

  Json toJson() => {'id': id, 'name': name, 'items': itemIds};
}

class LibraryStore {
  late final preferences = SharedPreferencesAsync();

  static String newId() {
    final random = Random.secure();
    return List.generate(
      16,
      (_) => random.nextInt(256),
    ).map((part) => part.toRadixString(16).padLeft(2, '0')).join();
  }

  Future<String> deviceId() async {
    final saved = await preferences.getString('device-id');
    if (saved != null) return saved;
    final id = newId();
    await preferences.setString('device-id', id);
    return id;
  }

  String _key(String library) =>
      'lists.${base64Url.encode(utf8.encode(library))}';

  Future<List<CustomList>> readLists(String library) async {
    final value = await preferences.getString(_key(library));
    if (value == null) return [];
    return objects(jsonDecode(value)).map(CustomList.fromJson).toList();
  }

  Future<void> saveLists(String library, List<CustomList> lists) =>
      preferences.setString(
        _key(library),
        jsonEncode(lists.map((list) => list.toJson()).toList()),
      );
}
