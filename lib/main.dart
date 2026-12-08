// media_kit_video's adaptive controls use Flutter's in-SDK Material widgets.
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:http/http.dart' as http;

import 'emby.dart';
import 'library.dart';
import 'library_store.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const VenusApp());
}

class VenusApp extends StatelessWidget {
  const VenusApp({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = ColorScheme.fromSeed(
      seedColor: const Color(0xffaeb9ff),
      brightness: Brightness.dark,
      surface: const Color(0xff11131e),
    );
    return MaterialApp(
      title: 'Venus',
      debugShowCheckedModeBanner: false,
      locale: const Locale('zh', 'CN'),
      supportedLocales: const [Locale('zh', 'CN')],
      // ignore: deprecated_member_use
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      theme: ThemeData(
        colorScheme: scheme,
        scaffoldBackgroundColor: const Color(0xff11131e),
        inputDecorationTheme: const InputDecorationTheme(
          border: OutlineInputBorder(),
        ),
      ),
      home: const _Home(),
    );
  }
}

class _Home extends StatefulWidget {
  const _Home();

  @override
  State<_Home> createState() => _HomeState();
}

class _HomeState extends State<_Home> {
  final _store = LibraryStore();
  final _http = http.Client();
  final _address = TextEditingController();
  final _username = TextEditingController();
  final _password = TextEditingController();
  EmbyClient? _emby;
  SavedLists? _lists;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _restore();
  }

  Future<void> _restore() async {
    try {
      final address = await _store.preferences.getString('last-server');
      final username = await _store.preferences.getString('last-user');
      if (!mounted) return;
      if (_address.text.isEmpty) _address.text = address ?? '';
      if (_username.text.isEmpty) _username.text = username ?? '';
    } catch (_) {
      // Login remains available if the last-used fields cannot be read.
    }
  }

  Future<void> _connect() async {
    if (_busy) return;
    if (_username.text.trim().isEmpty) {
      setState(() => _error = '请输入 Emby 用户名。');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final client = EmbyClient(
        EmbyClient.parseAddress(_address.text),
        await _store.deviceId(),
        _http,
      );
      await client.login(_username.text.trim(), _password.text);
      final lists = SavedLists(
        _store,
        client.libraryKey,
        await _store.readLists(client.libraryKey),
      );
      if (!mounted) {
        lists.dispose();
        return;
      }
      _password.clear();
      setState(() {
        _emby = client;
        _lists = lists;
      });
      await _rememberConnection(client);
    } on VenusException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (_) {
      if (mounted) setState(() => _error = '无法读取本机设置或登录数据。');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _rememberConnection(EmbyClient client) async {
    try {
      await _store.preferences.setString('last-server', client.base.toString());
      if (!mounted) return;
      await _store.preferences.setString('last-user', _username.text.trim());
    } catch (_) {
      // The authenticated session does not depend on saved form fields.
    }
  }

  Future<void> _disconnect() async {
    if (_busy) return;
    final client = _emby;
    if (client == null) return;
    setState(() => _busy = true);
    final lists = _lists;
    try {
      await client.logout();
    } finally {
      if (mounted) {
        setState(() {
          _emby = null;
          _lists = null;
          _busy = false;
        });
        lists?.dispose();
      }
    }
  }

  @override
  void dispose() {
    _lists?.dispose();
    _http.close();
    _address.dispose();
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_emby case final client?) {
      return LibraryScreen(
        emby: client,
        lists: _lists!,
        onDisconnect: _disconnect,
      );
    }
    final colors = Theme.of(context).colorScheme;
    return Scaffold(
      body: DecoratedBox(
        decoration: const BoxDecoration(
          gradient: RadialGradient(
            center: Alignment(-0.65, -0.8),
            radius: 1.1,
            colors: [Color(0xff2b3052), Color(0xff11131e)],
          ),
        ),
        child: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      Icons.motion_photos_on_outlined,
                      color: colors.primary,
                      size: 42,
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'Venus',
                      style: Theme.of(context).textTheme.displayMedium
                          ?.copyWith(
                            fontWeight: FontWeight.w700,
                            letterSpacing: -2,
                          ),
                    ),
                    const SizedBox(height: 32),
                    Text(
                      '连接 Emby',
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: _address,
                      enabled: !_busy,
                      keyboardType: TextInputType.url,
                      autocorrect: false,
                      decoration: const InputDecoration(
                        labelText: '服务器地址',
                        hintText: 'http://192.168.1.10:8096',
                        prefixIcon: Icon(Icons.dns_outlined),
                      ),
                      textInputAction: TextInputAction.next,
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _username,
                      enabled: !_busy,
                      decoration: const InputDecoration(
                        labelText: '用户名',
                        prefixIcon: Icon(Icons.person_outline),
                      ),
                      textInputAction: TextInputAction.next,
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _password,
                      enabled: !_busy,
                      obscureText: true,
                      onSubmitted: (_) => _connect(),
                      decoration: const InputDecoration(
                        labelText: '密码',
                        prefixIcon: Icon(Icons.lock_outline),
                      ),
                    ),
                    if (_error case final error?) ...[
                      const SizedBox(height: 12),
                      Text(error, style: TextStyle(color: colors.error)),
                    ],
                    const SizedBox(height: 20),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton.icon(
                        onPressed: _busy ? null : _connect,
                        icon: _busy
                            ? const SizedBox.square(
                                dimension: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.arrow_forward),
                        label: Text(_busy ? '正在连接' : '连接服务器'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
