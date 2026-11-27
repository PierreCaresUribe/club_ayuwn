import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';
import 'notice_inbox_controller.dart';

typedef _Group = ({int id, String name});
typedef _Notice = ({
  String id,
  String title,
  String destination,
  String author,
  String date,
  String? body,
  bool canWithdraw,
  bool urgent,
  bool isRead,
});

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

class _NoticeApi {
  _NoticeApi(this.token, http.Client Function()? factory)
    : client = factory?.call() ?? http.Client();
  final String token;
  final http.Client client;

  Future<dynamic> call(
    String method,
    String path, [
    Map<String, Object>? data,
    List<int> expected = const [200, 201],
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer $token';
    if (data != null) {
      request.headers['Content-Type'] = 'application/json; charset=UTF-8';
      request.body = jsonEncode(data);
    }
    final response = await client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 30));
    if (!expected.contains(response.statusCode))
      throw _Failure(response.statusCode);
    if (response.statusCode == 204) return null;
    return jsonDecode(utf8.decode(response.bodyBytes));
  }

  void close() => client.close();
}

_Notice _parseNotice(dynamic value) {
  if (value case {
    'id': final String id,
    'title': final String title,
    'scope': final String scope,
    'group_name': final Object? group,
    'author_name': final String author,
    'created_at': final String createdAt,
    'created_at_display': final String date,
    'body': final String body,
  }) {
    if (!RegExp(r'^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$')
            .hasMatch(id) ||
        DateTime.tryParse(createdAt) == null ||
        (scope != 'general' && (scope != 'group' || group is! String))) {
      throw const FormatException();
    }
    return (
      id: id,
      title: title,
      destination: scope == 'general' ? 'General' : group as String,
      author: author,
      date: date,
      body: body,
      canWithdraw: value['can_withdraw'] == true,
      urgent: value['is_urgent'] == true,
      isRead: value['is_read'] != false,
    );
  }
  throw const FormatException();
}

String _errorMessage(Object error) => switch (error) {
  _Failure(status: 403) => 'Tu cuenta no tiene permiso para realizar esta acción. Actualiza los avisos.',
  _Failure(status: 400) => 'Revisa el destinatario, el título y el mensaje.',
  _Failure(status: 409) => 'Este envío ya tiene otro contenido. Vuelve a la bandeja y revisa lo publicado.',
  _Failure(status: 404) => 'La página o el aviso ya no está disponible.',
  TimeoutException() => 'El servidor tardó demasiado. Vuelve a intentar.',
  http.ClientException() => 'No se pudo conectar al club. Revisa tu conexión.',
  FormatException() => 'El servidor devolvió una respuesta no válida.',
  _ => 'No se pudo completar la operación. Vuelve a intentar.',
};

class NoticesPage extends StatefulWidget {
  const NoticesPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
    this.initialDeliveryId,
    this.openFromNotification = false,
    this.onOpeningHandled,
    this.inbox,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  final String? initialDeliveryId;
  final bool openFromNotification;
  final void Function(String?)? onOpeningHandled;
  final NoticeInboxController? inbox;

  @override
  State<NoticesPage> createState() => _NoticesPageState();
}

class _NoticesPageState extends State<NoticesPage> {
  late final _api = _NoticeApi(widget.accessToken, widget.clientFactory);
  List<_Notice> _items = [];
  List<_Group> _groups = [];
  bool _busy = false,
      _loaded = false,
      _canPublish = false,
      _canGeneral = false,
      _hasNext = false;
  int _page = 1, _total = 0;
  String? _error;
  String? _pendingDelivery;
  int _snapshot = 0;
  bool _reloadAfterBusy = false;
  bool get _active => mounted && (ModalRoute.of(context)?.isActive ?? false);

  @override
  void initState() {
    super.initState();
    _pendingDelivery = widget.initialDeliveryId;
    _snapshot = widget.inbox?.snapshotVersion ?? 0;
    widget.inbox?.addListener(_inboxChanged);
    if (widget.openFromNotification && _pendingDelivery == null)
      widget.onOpeningHandled?.call(null);
    _load(1);
  }

  @override
  void dispose() {
    widget.inbox?.removeListener(_inboxChanged);
    _api.close();
    super.dispose();
  }

  void _inboxChanged() {
    if (!mounted || _snapshot == widget.inbox?.snapshotVersion) return;
    _snapshot = widget.inbox!.snapshotVersion;
    if (_busy) {
      _reloadAfterBusy = true;
    } else {
      unawaited(_load(_page));
    }
  }

  void _fail(Object error) {
    if (!_active) return;
    if (error case _Failure(status: 401)) {
      Navigator.of(context).pop(true);
      return;
    }
    setState(() {
      _error = _errorMessage(error);
      _items = [];
    });
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _items = [];
      _canPublish = false;
    });
    try {
      final responses = await Future.wait([
        _api.call('GET', '/api/avisos/?page=$page'),
        _api.call('GET', '/api/avisos/opciones/'),
      ]);
      final list = responses[0], options = responses[1];
      if (list case {
        'count': final int count,
        'next': final Object? next,
        'results': final List results,
      }) {
        if (count < 0 || (next != null && next is! String))
          throw const FormatException();
        if (options case {
          'can_publish': final bool canPublish,
          'can_publish_general': final bool general,
          'groups': final List groups,
        }) {
          final parsedGroups = <_Group>[
            for (final group in groups)
              switch (group) {
                {'id': final int id, 'name': final String name} when id > 0 => (
                  id: id,
                  name: name,
                ),
                _ => throw const FormatException(),
              },
          ];
          final notices = results.map(_parseNotice).toList();
          if (!_active) return;
          setState(() {
            _items = notices;
            _groups = parsedGroups;
            _canPublish = canPublish && (general || parsedGroups.isNotEmpty);
            _canGeneral = general;
            _page = page;
            _total = count;
            _hasNext = next != null;
            _loaded = true;
          });
        } else {
          throw const FormatException();
        }
      } else {
        throw const FormatException();
      }
    } on Exception catch (error) {
      _fail(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (mounted && _loaded && _error == null && _pendingDelivery != null) {
      await _openNotification();
    } else if (mounted && _reloadAfterBusy) {
      _reloadAfterBusy = false;
      unawaited(_load(_page));
    }
  }

  Future<void> _open(_Notice summary) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    late final _Notice notice;
    try {
      // Fetch again so a revoked relationship cannot open an old list entry.
      notice = _parseNotice(
        await _api.call('GET', '/api/avisos/${summary.id}/'),
      );
    } on Exception catch (error) {
      _fail(error);
      return;
    } finally {
      // Loading ends with the request, not when the reader closes the dialog.
      if (mounted) setState(() => _busy = false);
    }
    if (!_active) return;
    await _showNotice(notice);
  }

  Future<void> _openNotification() async {
    final delivery = _pendingDelivery;
    if (_busy ||
        delivery == null ||
        !RegExp(noticeDeliveryPattern).hasMatch(delivery))
      return;
    setState(() => _busy = true);
    _Notice? notice;
    try {
      notice = _parseNotice(
        await _api.call('GET', '/api/avisos/notificaciones/$delivery/'),
      );
      if (!_active) return;
      _pendingDelivery = null;
      widget.onOpeningHandled?.call(delivery);
    } on Exception catch (error) {
      if (error is _Failure && [403, 404].contains(error.status)) {
        _pendingDelivery = null;
        widget.onOpeningHandled?.call(delivery);
      }
      _fail(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (_active && notice != null) await _showNotice(notice);
  }

  Future<void> _showNotice(_Notice notice) async {
    if (!_active) return;
    final dialog = showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(notice.title),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (notice.urgent)
                const Chip(
                  label: Text('Urgente'),
                  avatar: Icon(Icons.priority_high),
                ),
              Text(
                'Destinatarios: ${notice.destination}\n${notice.author} · ${notice.date}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
              const SizedBox(height: 16),
              SelectableText(notice.body!),
            ],
          ),
        ),
        actions: [
          if (notice.canWithdraw)
            TextButton(
              key: const ValueKey('withdraw-notice'),
              onPressed: () => Navigator.pop(context, true),
              style: TextButton.styleFrom(
                foregroundColor: Theme.of(context).colorScheme.error,
              ),
              child: const Text('Retirar aviso'),
            ),
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cerrar'),
          ),
        ],
      ),
    );
    if (!notice.isRead) unawaited(_markRead(notice));
    final withdraw = await dialog;
    if (withdraw == true && mounted) await _withdraw(notice);
  }

  Future<void> _markRead(_Notice notice) async {
    if (mounted) {
      try {
        final result = await _api.call(
          'POST',
          '/api/avisos/${notice.id}/leer/',
          const {},
        );
        if (result is! Map ||
            result['id'] != notice.id ||
            result['is_read'] != true)
          throw const FormatException();
        if (!_active) return;
        setState(
          () => _items = [
            for (final row in _items)
              row.id == notice.id
                  ? (
                      id: row.id,
                      title: row.title,
                      destination: row.destination,
                      author: row.author,
                      date: row.date,
                      body: row.body,
                      canWithdraw: row.canWithdraw,
                      urgent: row.urgent,
                      isRead: true,
                    )
                  : row,
          ],
        );
        unawaited(widget.inbox?.refresh());
      } on Exception catch (error) {
        _fail(error);
      }
    }
  }

  Future<void> _withdraw(_Notice notice) async {
    String draftReason = '';
    final reason = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('¿Retirar este aviso?'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Dejará de mostrarse en la bandeja. Se conservará un registro de quién lo retiró y cuándo.',
              ),
              const SizedBox(height: 16),
              TextField(
                key: const ValueKey('notice-withdrawal-reason'),
                maxLength: 300,
                minLines: 1,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Motivo (opcional)',
                  hintText: 'Por ejemplo, publicación por error.',
                ),
                onChanged: (value) => draftReason = value,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            key: const ValueKey('confirm-withdraw-notice'),
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(context).colorScheme.error,
              foregroundColor: Theme.of(context).colorScheme.onError,
            ),
            onPressed: () => Navigator.pop(context, draftReason.trim()),
            child: const Text('Retirar aviso'),
          ),
        ],
      ),
    );
    if (reason == null || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    var completed = false;
    try {
      await _api.call(
        'POST',
        '/api/avisos/${notice.id}/retirar/',
        {'reason': reason},
        const [204],
      );
      completed = true;
    } on Exception catch (error) {
      _fail(error);
      if (mounted &&
          (error is TimeoutException ||
              error is http.ClientException ||
              (error is _Failure && error.status >= 500))) {
        setState(
          () => _error = 'No pudimos confirmar el retiro. Actualiza la bandeja antes de volver a intentarlo.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (completed && mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Aviso retirado.')));
      await _load(1);
    }
  }

  Future<void> _compose() async {
    if (_busy || !_canPublish) return;
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => _NoticeComposePage(
          accessToken: widget.accessToken,
          canGeneral: _canGeneral,
          groups: _groups,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.of(context).pop(true);
      return;
    }
    if (result == 'published') {
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Aviso publicado.')));
    }
    await _load(1);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Avisos del club'),
      actions: [
        if (_canPublish)
          IconButton(
            onPressed: _busy ? null : _compose,
            icon: const Icon(Icons.add),
            tooltip: 'Publicar aviso',
          ),
        IconButton(
          onPressed: _busy ? null : () => _load(1),
          icon: const Icon(Icons.refresh),
          tooltip: 'Actualizar avisos',
        ),
      ],
    ),
    body: SafeArea(
      child: Column(
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.all(16),
              child: Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          if (_loaded && !_busy && _error == null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  '$_total avisos disponibles',
                  style: Theme.of(context).textTheme.labelLarge,
                ),
              ),
            ),
          Expanded(
            child: _items.isEmpty
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Text(
                        _busy
                            ? 'Cargando avisos…'
                            : _error != null
                            ? 'Pulsa actualizar para volver a intentar.'
                            : 'Todavía no hay avisos para tu cuenta.',
                        textAlign: TextAlign.center,
                      ),
                    ),
                  )
                : ListView.separated(
                    padding: const EdgeInsets.all(16),
                    itemCount: _items.length,
                    separatorBuilder: (_, index) => const SizedBox(height: 10),
                    itemBuilder: (context, index) {
                      final item = _items[index];
                      final theme = Theme.of(context);
                      final colors = theme.colorScheme;
                      return Card.outlined(
                        color: item.isRead
                            ? null
                            : Color.alphaBlend(
                                colors.primary.withValues(alpha: 0.12),
                                colors.surface,
                              ),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(16),
                          side: BorderSide(
                            color: item.isRead
                                ? colors.outlineVariant
                                : Color.lerp(
                                    colors.outlineVariant,
                                    colors.primary,
                                    0.2,
                                  )!,
                            width: 1,
                          ),
                        ),
                        clipBehavior: Clip.antiAlias,
                        child: ListTile(
                          subtitleTextStyle: theme.textTheme.bodyMedium
                              ?.copyWith(color: colors.onSurfaceVariant),
                          contentPadding: const EdgeInsets.symmetric(
                            horizontal: 16,
                            vertical: 10,
                          ),
                          leading: Icon(
                            item.urgent
                                ? Icons.priority_high
                                : Icons.campaign_outlined,
                            color: item.urgent ? colors.error : null,
                          ),
                          title: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Expanded(
                                child: Text(
                                  item.title,
                                  style: item.isRead
                                      ? null
                                      : const TextStyle(
                                          fontWeight: FontWeight.bold,
                                        ),
                                ),
                              ),
                              if (!item.isRead)
                                Padding(
                                  padding: const EdgeInsets.only(
                                    left: 10,
                                    top: 6,
                                  ),
                                  child: Semantics(
                                    label: 'Sin leer',
                                    child: Container(
                                      width: 8,
                                      height: 8,
                                      decoration: const BoxDecoration(
                                        color: Color(0xFFE53935),
                                        shape: BoxShape.circle,
                                      ),
                                    ),
                                  ),
                                ),
                            ],
                          ),
                          subtitle: Padding(
                            padding: const EdgeInsets.only(top: 6),
                            child: Text(
                              '${item.urgent ? 'Urgente\n' : ''}Destinatarios: ${item.destination}\n${item.author} · ${item.date}',
                            ),
                          ),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: _busy ? null : () => _open(item),
                        ),
                      );
                    },
                  ),
          ),
          if (_loaded && (_page > 1 || _hasNext))
            Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  TextButton(
                    onPressed: _busy || _page <= 1
                        ? null
                        : () => _load(_page - 1),
                    child: const Text('Anterior'),
                  ),
                  Text('Página $_page'),
                  TextButton(
                    onPressed: _busy || !_hasNext
                        ? null
                        : () => _load(_page + 1),
                    child: const Text('Siguiente'),
                  ),
                ],
              ),
            ),
        ],
      ),
    ),
  );
}

class _NoticeComposePage extends StatefulWidget {
  const _NoticeComposePage({
    required this.accessToken,
    required this.canGeneral,
    required this.groups,
    this.clientFactory,
  });
  final String accessToken;
  final bool canGeneral;
  final List<_Group> groups;
  final http.Client Function()? clientFactory;

  @override
  State<_NoticeComposePage> createState() => _NoticeComposePageState();
}

class _NoticeComposePageState extends State<_NoticeComposePage> {
  final _form = GlobalKey<FormState>();
  final _title = TextEditingController(), _body = TextEditingController();
  final _requestId = newRequestId();
  late final _api = _NoticeApi(widget.accessToken, widget.clientFactory);
  late int _target = widget.canGeneral ? 0 : widget.groups.first.id;
  Map<String, Object>? _pending;
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _title.dispose();
    _body.dispose();
    _api.close();
    super.dispose();
  }

  Future<void> _publish() async {
    if (_busy || (_pending == null && !_form.currentState!.validate())) return;
    FocusScope.of(context).unfocus();
    _pending ??= {
      'request_id': _requestId,
      'scope': _target == 0 ? 'general' : 'group',
      if (_target != 0) 'group_id': _target,
      'title': _title.text.trim(),
      'body': _body.text.trim(),
    };
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      _parseNotice(await _api.call('POST', '/api/avisos/', _pending));
      if (mounted) Navigator.of(context).pop('published');
    } on _Failure catch (error) {
      if (!mounted) return;
      if (error.status == 401) {
        Navigator.of(context).pop('expired');
        return;
      }
      setState(() {
        _error = error.status >= 500
            ? 'No pudimos confirmar la publicación. Reintenta aquí para evitar duplicados.'
            : _errorMessage(error);
        if (error.status >= 400 && error.status < 500) _pending = null;
      });
    } on Exception {
      if (mounted)
        setState(
          () => _error = 'No pudimos confirmar la publicación. Reintenta aquí para evitar duplicados. También puedes volver a la bandeja y revisar si aparece.',
        );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final enabled = !_busy && _pending == null;
    return Scaffold(
      appBar: AppBar(title: const Text('Publicar aviso')),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Form(
            key: _form,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                DropdownButtonFormField<int>(
                  initialValue: _target,
                  decoration: const InputDecoration(labelText: 'Destinatarios'),
                  isExpanded: true,
                  items: [
                    if (widget.canGeneral)
                      const DropdownMenuItem(
                        value: 0,
                        child: Text('General · cuentas activas del club'),
                      ),
                    for (final group in widget.groups)
                      DropdownMenuItem(
                        value: group.id,
                        child: Text(group.name),
                      ),
                  ],
                  onChanged: enabled
                      ? (value) {
                          if (value != null) setState(() => _target = value);
                        }
                      : null,
                ),
                const SizedBox(height: 18),
                TextFormField(
                  key: const ValueKey('notice-title'),
                  controller: _title,
                  enabled: enabled,
                  maxLength: 120,
                  textCapitalization: TextCapitalization.sentences,
                  decoration: const InputDecoration(labelText: 'Título'),
                  validator: (value) => value == null || value.trim().isEmpty
                      ? 'Escribe un título.'
                      : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  key: const ValueKey('notice-body'),
                  controller: _body,
                  enabled: enabled,
                  minLines: 4,
                  maxLines: 8,
                  maxLength: 2000,
                  textCapitalization: TextCapitalization.sentences,
                  decoration: const InputDecoration(
                    labelText: 'Mensaje',
                    hintText: 'Información del club. Evita datos personales o médicos.',
                  ),
                  validator: (value) => value == null || value.trim().isEmpty
                      ? 'Escribe el mensaje.'
                      : null,
                ),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 16),
                    child: Text(
                      _error!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: _busy ? null : _publish,
                  icon: const Icon(Icons.send_outlined),
                  label: Text(
                    _busy
                        ? 'Publicando…'
                        : _pending == null
                        ? 'Publicar'
                        : 'Reintentar publicación',
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
