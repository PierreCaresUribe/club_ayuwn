import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

String _money(Object? amount) {
  if (amount == null) return 'Sin excepción individual';
  if (amount == 0) return r'$0 CLP · Beca completa';
  final digits = '$amount'.replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => '.',
  );
  return '\$$digits CLP';
}

const _months = [
  'Enero',
  'Febrero',
  'Marzo',
  'Abril',
  'Mayo',
  'Junio',
  'Julio',
  'Agosto',
  'Septiembre',
  'Octubre',
  'Noviembre',
  'Diciembre',
];

String _monthName(String value) {
  final parts = value.split('-');
  final month = parts.length == 2 ? int.tryParse(parts[1]) : null;
  return month == null || month < 1 || month > 12
      ? value
      : '${_months[month - 1]} de ${parts[0]}';
}

Future<String?> _chooseMonth(BuildContext context, String value) =>
    showDialog<String>(
      context: context,
      builder: (_) => _MonthPicker(value: value),
    );

Future<String?> selectBillingMonth(BuildContext context, String value) =>
    _chooseMonth(context, value);
String billingMonthName(String value) => _monthName(value);

Future<Map<String, dynamic>?> selectBillingTarget(
  BuildContext context, {
  required Future<Map<String, dynamic>> Function(
    String,
    String, [
    Map<String, Object?>?,
  ])
  call,
  required String Function(int, String) path,
  required String title,
}) => showDialog<Map<String, dynamic>>(
  context: context,
  builder: (_) => _TargetPicker(call: call, path: path, title: title),
);

class _MonthPicker extends StatefulWidget {
  const _MonthPicker({required this.value});
  final String value;
  @override
  State<_MonthPicker> createState() => _MonthPickerState();
}

class _MonthPickerState extends State<_MonthPicker> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _year;
  late int _month;
  @override
  void initState() {
    super.initState();
    _year = TextEditingController(text: widget.value.substring(0, 4));
    _month = int.parse(widget.value.substring(5));
  }

  @override
  void dispose() {
    _year.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Elegir mes y año'),
    content: SizedBox(
      width: 360,
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            DropdownButtonFormField<int>(
              initialValue: _month,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Mes'),
              items: [
                for (var i = 1; i <= 12; i++)
                  DropdownMenuItem(value: i, child: Text(_months[i - 1])),
              ],
              onChanged: (value) => setState(() => _month = value!),
            ),
            const SizedBox(height: 18),
            TextFormField(
              controller: _year,
              keyboardType: TextInputType.number,
              inputFormatters: [
                FilteringTextInputFormatter.digitsOnly,
                LengthLimitingTextInputFormatter(4),
              ],
              decoration: const InputDecoration(labelText: 'Año'),
              validator: (value) {
                final year = int.tryParse(value ?? '');
                return year == null || year < 1900 || year > 9999
                    ? 'Ingresa un año válido.'
                    : null;
              },
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancelar'),
      ),
      FilledButton(
        onPressed: () {
          if (_form.currentState!.validate())
            Navigator.pop(
              context,
              '${_year.text}-${_month.toString().padLeft(2, '0')}',
            );
        },
        child: const Text('Usar este mes'),
      ),
    ],
  );
}

String _message(Object error) {
  if (error is _Failure) {
    if (error.status == 403)
      return 'Solo Administración puede consultar y configurar tarifas.';
    if (error.status == 409)
      return 'La tarifa cambió o el envío ya fue utilizado. Actualiza antes de continuar.';
    if (error.status == 400) return 'Revisa el monto, el mes y el motivo.';
  }
  return 'No pudimos confirmar el resultado. Comprueba la conexión y vuelve a intentar.';
}

typedef _Call = Future<Map<String, dynamic>> Function(
  String method,
  String path, [
  Map<String, Object?>? body,
]);
bool _validRow(dynamic row) =>
    row is Map<String, dynamic> &&
    row['id'] is String &&
    row['target_id'] is int &&
    row['target_name'] is String &&
    row['revision'] is int &&
    row['month'] is String &&
    (row['amount'] == null || row['amount'] is int);

class TariffsPage extends StatefulWidget {
  const TariffsPage({super.key, required this.accessToken, this.clientFactory});
  final String accessToken;
  final http.Client Function()? clientFactory;
  @override
  State<TariffsPage> createState() => _TariffsPageState();
}

class _TariffsPageState extends State<TariffsPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  List<Map<String, dynamic>> _rows = [];
  Map<String, Object?>? _pending;
  String? _month, _error, _pendingName;
  String _kind = 'group';
  int _page = 1;
  bool _busy = false, _loaded = false, _next = false, _expired = false;

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _pending = null;
    _client.close();
    _search.dispose();
    super.dispose();
  }

  Future<Map<String, dynamic>> _request(
    String method,
    String path, [
    Map<String, Object?>? body,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 20));
    if (response.statusCode == 401 && mounted && !_expired) {
      _expired = true;
      _pending = null;
      final route = ModalRoute.of(context);
      Navigator.of(context).popUntil((item) => item == route);
      Navigator.of(context).pop(true);
    }
    if (response.statusCode == 403 && mounted && !_expired) {
      setState(() {
        _rows = [];
        _loaded = false;
        _pending = null;
        _pendingName = null;
        _error = _message(const _Failure(403));
      });
    }
    if (response.statusCode != 200 && response.statusCode != 201)
      throw _Failure(response.statusCode);
    final result = jsonDecode(utf8.decode(response.bodyBytes));
    if (result is! Map<String, dynamic>) throw const FormatException();
    return result;
  }

  String _path(String path, {int page = 1, String? search}) => Uri(
    path: path,
    queryParameters: {
      'kind': _kind,
      if (_month != null) 'month': _month!,
      'page': '$page',
      'search': search ?? _search.text.trim(),
    },
  ).toString();

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _error = null;
    });
    try {
      final result = await _request('GET', _path('/api/tarifas/', page: page));
      if (!mounted || _expired) return;
      if (result['results'] is! List ||
          result['month'] is! String ||
          result['count'] is! int ||
          !RegExp(r'^\d{4}-\d{2}$').hasMatch(result['month']) ||
          !(result['results'] as List).every(_validRow))
        throw const FormatException();
      setState(() {
        _rows = List<Map<String, dynamic>>.from(result['results']);
        _month = result['month'];
        _page = page;
        _next = result['next'] != null;
        _loaded = true;
      });
    } catch (error) {
      if (mounted && !_expired)
        setState(() {
          _error = _message(error);
          if (error is _Failure && error.status == 403) _pending = null;
        });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickMonth() async {
    final selected = await _chooseMonth(context, _month!);
    if (!mounted || selected == null) return;
    setState(() => _month = selected);
    await _load();
  }

  Future<void> _edit([Map<String, dynamic>? row]) async {
    if (_busy || !_loaded || _expired) return;
    Map<String, dynamic>? target;
    Map<String, dynamic>? contextData;
    final pending = _pending;
    if (pending != null) {
      target = {'id': pending['target_id'], 'name': _pendingName!};
    } else {
      target = row == null
          ? await showDialog<Map<String, dynamic>>(
              context: context,
              builder: (_) => _TargetPicker(
                call: _request,
                path: (page, search) =>
                    _path('/api/tarifas/opciones/', page: page, search: search),
                title: _kind == 'group' ? 'Elegir grupo' : 'Elegir alumna',
              ),
            )
          : {'id': row['target_id'], 'name': row['target_name']};
      if (!mounted || _expired || target == null) return;
      setState(() {
        _busy = true;
        _error = null;
      });
      try {
        contextData = await _request(
          'GET',
          '/api/tarifas/destino/$_kind/${target['id']}/?month=$_month',
        );
        if (contextData['tariff'] != null && !_validRow(contextData['tariff']))
          throw const FormatException();
      } catch (error) {
        if (mounted && !_expired)
          setState(() {
            _error = _message(error);
            _rows = [];
            _loaded = false;
          });
        return;
      } finally {
        if (mounted) setState(() => _busy = false);
      }
    }
    if (!mounted || _expired || target == null) return;
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _TariffEditor(
        call: _request,
        target: target!,
        kind: pending?['kind'] as String? ?? _kind,
        month: pending?['month'] as String? ?? _month!,
        tariff: contextData?['tariff'],
        preview: contextData?['preview'],
        pending: pending,
        onSavedMonth: (month) => _month = month,
        remember: (body) {
          _pending = Map<String, Object?>.unmodifiable(body);
          _pendingName = target!['name'];
        },
        clear: () {
          _pending = null;
          _pendingName = null;
        },
      ),
    );
    if (!mounted || _expired) return;
    setState(() {});
    if (result == true) await _load();
  }

  Future<void> _history(Map<String, dynamic> row) async {
    final result = await showDialog<bool>(
      context: context,
      builder: (_) => _History(call: _request, row: row),
    );
    if (!mounted || _expired) return;
    if (result == true) await _load();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Tarifas mensuales')),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Configura tarifas por mes. Las excepciones individuales reemplazan la tarifa del grupo. Esto no emite cobros.',
        ),
        const SizedBox(height: 16),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'group', label: Text('Grupos')),
            ButtonSegment(value: 'student', label: Text('Excepciones')),
          ],
          selected: {_kind},
          onSelectionChanged: _busy || _pending != null
              ? null
              : (value) {
                  setState(() {
                    _kind = value.first;
                    _search.clear();
                  });
                  _load();
                },
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _busy || _month == null || _pending != null
              ? null
              : _pickMonth,
          icon: const Icon(Icons.calendar_month),
          label: Text(
            _month == null
                ? 'Cargando mes…'
                : 'Filtrar por mes: ${_monthName(_month!)}',
          ),
        ),
        TextField(
          controller: _search,
          enabled: !_busy,
          decoration: InputDecoration(
            labelText: 'Buscar por nombre',
            suffixIcon: IconButton(
              onPressed: _busy ? null : () => _load(),
              icon: const Icon(Icons.search),
            ),
          ),
          onSubmitted: (_) => _load(),
        ),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: !_loaded || _busy ? null : () => _edit(),
          icon: const Icon(Icons.edit_outlined),
          label: Text(
            _pending != null
                ? 'Reintentar envío pendiente'
                : _kind == 'group'
                ? 'Configurar tarifa de grupo'
                : 'Configurar excepción individual',
          ),
        ),
        if (_pending != null)
          const Padding(
            padding: EdgeInsets.only(top: 12),
            child: Text(
              'Hay un envío sin confirmar. Reintenta el mismo envío antes de hacer otro cambio.',
            ),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: _busy ? null : () => _load(),
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar'),
          ),
        ),
        if (_busy) const LinearProgressIndicator(),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
        if (_loaded && _rows.isEmpty)
          const Text('No hay tarifas configuradas para esta búsqueda y mes.'),
        for (final row in _rows)
          Card.outlined(
            margin: const EdgeInsets.only(bottom: 16),
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    row['target_name'],
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 10),
                  Text(_money(row['amount'])),
                  const SizedBox(height: 8),
                  Text('Vigencia: ${_monthName(row['month'])}'),
                  Wrap(
                    spacing: 12,
                    children: [
                      TextButton(
                        onPressed: _busy || _pending != null
                            ? null
                            : () => _edit(row),
                        child: const Text('Modificar'),
                      ),
                      TextButton(
                        onPressed: _busy ? null : () => _history(row),
                        child: const Text('Historial'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        if (_loaded)
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: _busy || _page == 1 ? null : () => _load(_page - 1),
                child: const Text('Anterior'),
              ),
              Text('Página $_page'),
              TextButton(
                onPressed: _busy || !_next ? null : () => _load(_page + 1),
                child: const Text('Siguiente'),
              ),
            ],
          ),
      ],
    ),
  );
}

class _TargetPicker extends StatefulWidget {
  const _TargetPicker({
    required this.call,
    required this.path,
    required this.title,
  });
  final _Call call;
  final String Function(int, String) path;
  final String title;
  @override
  State<_TargetPicker> createState() => _TargetPickerState();
}

class _TargetPickerState extends State<_TargetPicker> {
  final _search = TextEditingController();
  List<dynamic> _rows = [];
  bool _busy = false, _next = false;
  int _page = 1;
  String? _error;
  @override
  void initState() {
    super.initState();
    _load(1);
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _rows = [];
      _error = null;
    });
    try {
      final data = await widget.call(
        'GET',
        widget.path(page, _search.text.trim()),
      );
      if (data['results'] is! List ||
          !(data['results'] as List).every(
            (r) => r is Map && r['id'] is int && r['name'] is String,
          ))
        throw const FormatException();
      if (mounted)
        setState(() {
          _rows = data['results'];
          _next = data['next'] != null;
          _page = page;
        });
    } catch (error) {
      if (mounted) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.title),
    content: SizedBox(
      width: 440,
      height: 380,
      child: Column(
        children: [
          TextField(
            controller: _search,
            enabled: !_busy,
            decoration: InputDecoration(
              labelText: 'Buscar nombre',
              suffixIcon: IconButton(
                onPressed: _busy ? null : () => _load(1),
                icon: const Icon(Icons.search),
              ),
            ),
            onSubmitted: (_) => _load(1),
          ),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null) Text(_error!),
          Expanded(
            child: ListView(
              children: [
                for (final row in _rows)
                  ListTile(
                    title: Text(row['name']),
                    onTap: _busy
                        ? null
                        : () => Navigator.pop(
                            context,
                            Map<String, dynamic>.from(row),
                          ),
                  ),
              ],
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: _busy || _page == 1 ? null : () => _load(_page - 1),
                child: const Text('Anterior'),
              ),
              TextButton(
                onPressed: _busy || !_next ? null : () => _load(_page + 1),
                child: const Text('Siguiente'),
              ),
            ],
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancelar'),
      ),
    ],
  );
}

class _TariffEditor extends StatefulWidget {
  const _TariffEditor({
    required this.call,
    required this.target,
    required this.kind,
    required this.month,
    required this.remember,
    required this.clear,
    required this.onSavedMonth,
    this.tariff,
    this.preview,
    this.pending,
  });
  final _Call call;
  final Map<String, dynamic> target;
  final String kind, month;
  final Map<String, dynamic>? tariff, preview;
  final Map<String, Object?>? pending;
  final void Function(Map<String, Object?>) remember;
  final VoidCallback clear;
  final ValueChanged<String> onSavedMonth;
  @override
  State<_TariffEditor> createState() => _TariffEditorState();
}

class _TariffEditorState extends State<_TariffEditor> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _amount, _reason;
  Map<String, Object?>? _body;
  Map<String, dynamic>? _tariff, _preview;
  late String _month;
  bool _remove = false, _busy = false, _blocked = false;
  String? _error;
  @override
  void initState() {
    super.initState();
    _body = widget.pending;
    _month = widget.month;
    _tariff = widget.tariff;
    _preview = widget.preview;
    final amount = widget.pending != null
        ? widget.pending!['amount']
        : widget.tariff?['amount'];
    _amount = TextEditingController(text: amount?.toString() ?? '');
    _reason = TextEditingController(
      text: widget.pending?['reason'] as String? ?? '',
    );
    _remove = widget.pending != null && amount == null;
  }

  @override
  void dispose() {
    _amount.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _changeMonth() async {
    final selected = await _chooseMonth(context, _month);
    if (!mounted || selected == null || selected == _month) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.call(
        'GET',
        '/api/tarifas/destino/${widget.kind}/${widget.target['id']}/?month=$selected',
      );
      if (result['month'] != selected ||
          (result['tariff'] != null && !_validRow(result['tariff'])))
        throw const FormatException();
      if (!mounted) return;
      setState(() {
        _month = selected;
        _tariff = result['tariff'];
        _preview = result['preview'];
        _amount.text = _tariff?['amount']?.toString() ?? '';
        _reason.clear();
        _remove = false;
      });
    } catch (error) {
      if (mounted)
        setState(() {
          _error = _message(error);
          _blocked = true;
          _tariff = null;
          _preview = null;
          _amount.clear();
        });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (_busy || _blocked || !_form.currentState!.validate()) return;
    _body ??= {
      'request_id': newRequestId(),
      'month': _month,
      'kind': widget.kind,
      'target_id': widget.target['id'],
      'revision': _tariff?['revision'] ?? 0,
      'amount': _remove ? null : int.parse(_amount.text),
      'reason': _reason.text.trim(),
    };
    widget.remember(_body!);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.call('POST', '/api/tarifas/', _body);
      if (!_validRow(result['tariff']) || result['receipt'] is! Map)
        throw const FormatException();
      widget.clear();
      widget.onSavedMonth(_body!['month'] as String);
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted)
        setState(() {
          _error = _message(error);
          if (error is _Failure && [400, 403, 409].contains(error.status)) {
            _blocked = true;
            widget.clear();
          }
        });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: AlertDialog(
      title: Text(
        widget.kind == 'group' ? 'Tarifa del grupo' : 'Excepción individual',
      ),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Form(
            key: _form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(widget.target['name']),
                const SizedBox(height: 8),
                const Text('Mes de vigencia'),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: _busy || _blocked || _body != null
                      ? null
                      : _changeMonth,
                  icon: const Icon(Icons.calendar_month),
                  label: Text(_monthName(_month)),
                ),
                if (_busy) const LinearProgressIndicator(),
                if (_preview != null) ...[
                  const SizedBox(height: 12),
                  Text(
                    'Referencia con grupo actual: ${_preview!['amount'] == null ? 'Sin tarifa' : _money(_preview!['amount'])}. No es un cobro emitido.',
                  ),
                ],
                const SizedBox(height: 20),
                TextFormField(
                  controller: _amount,
                  enabled: !_busy && _body == null && !_remove,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(
                    labelText: 'Monto mensual en CLP',
                    prefixText: r'$ ',
                  ),
                  validator: (value) {
                    if (_remove) return null;
                    final amount = int.tryParse(value ?? '');
                    return amount == null ||
                            amount < (widget.kind == 'group' ? 1 : 0) ||
                            amount > 2147483647
                        ? 'Ingresa un monto entero válido.'
                        : null;
                  },
                ),
                if (widget.kind == 'student') ...[
                  const SizedBox(height: 8),
                  const Text(
                    r'$0 representa una beca completa. No genera un pago electrónico de $0.',
                  ),
                  if (_tariff?['amount'] != null || _remove)
                    CheckboxListTile(
                      contentPadding: EdgeInsets.zero,
                      value: _remove,
                      onChanged: _busy || _body != null
                          ? null
                          : (value) => setState(() => _remove = value!),
                      title: const Text(
                        'Quitar excepción y usar tarifa del grupo',
                      ),
                    ),
                ],
                const SizedBox(height: 18),
                TextFormField(
                  controller: _reason,
                  enabled: !_busy && _body == null,
                  maxLength: 300,
                  maxLines: 2,
                  decoration: const InputDecoration(
                    labelText: 'Motivo del cambio',
                  ),
                  validator: (value) => value == null || value.trim().isEmpty
                      ? 'Indica el motivo.'
                      : null,
                ),
                if (_error != null)
                  Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.pop(context, _blocked),
          child: Text(_blocked ? 'Cerrar y actualizar' : 'Cerrar'),
        ),
        FilledButton(
          onPressed: _busy || _blocked ? null : _save,
          child: Text(
            _busy
                ? 'Guardando…'
                : _body == null
                ? 'Guardar tarifa'
                : 'Reintentar el mismo envío',
          ),
        ),
      ],
    ),
  );
}

class _History extends StatefulWidget {
  const _History({required this.call, required this.row});
  final _Call call;
  final Map<String, dynamic> row;
  @override
  State<_History> createState() => _HistoryState();
}

class _HistoryState extends State<_History> {
  List<dynamic> _rows = [];
  bool _busy = false, _next = false;
  String? _error;
  int _page = 1;
  @override
  void initState() {
    super.initState();
    _load(1);
  }

  Future<void> _load(int page) async {
    setState(() {
      _busy = true;
      _rows = [];
      _error = null;
    });
    try {
      final data = await widget.call(
        'GET',
        '/api/tarifas/${widget.row['id']}/historial/?page=$page',
      );
      if (data['results'] is! List ||
          !(data['results'] as List).every(
            (r) =>
                r is Map &&
                r['reason'] is String &&
                r['created_at_display'] is String &&
                r['actor_name'] is String &&
                (r['before_amount'] == null || r['before_amount'] is int) &&
                (r['after_amount'] == null || r['after_amount'] is int),
          ))
        throw const FormatException();
      if (mounted)
        setState(() {
          _rows = data['results'];
          _page = page;
          _next = data['next'] != null;
        });
    } catch (error) {
      if (mounted) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Historial de tarifa'),
    content: SizedBox(
      width: 460,
      height: 400,
      child: Column(
        children: [
          Text('${widget.row['target_name']} · ${widget.row['month']}'),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null) Text(_error!),
          Expanded(
            child: ListView(
              children: [
                for (final row in _rows)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${row['before_amount'] == null ? 'Sin tarifa previa' : _money(row['before_amount'])} → ${row['after_amount'] == null ? 'Usar tarifa de grupo' : _money(row['after_amount'])}',
                        ),
                        const SizedBox(height: 6),
                        Text(row['reason']),
                        Text(
                          '${row['actor_name']} · ${row['created_at_display']}',
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: _busy || _page == 1 ? null : () => _load(_page - 1),
                child: const Text('Anterior'),
              ),
              TextButton(
                onPressed: _busy || !_next ? null : () => _load(_page + 1),
                child: const Text('Siguiente'),
              ),
            ],
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cerrar'),
      ),
    ],
  );
}
