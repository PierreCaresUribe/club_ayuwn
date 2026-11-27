import 'package:flutter/material.dart';

class StudentIdentityControllers {
  final birth = TextEditingController();
  final address = TextEditingController();
  final addressMode = TextEditingController(text: 'none');
  final run = TextEditingController();
  List<TextEditingController> get all => [birth, address, addressMode, run];
  void load(dynamic data) {
    final map = data is Map ? data : const {};
    for (final entry in {
      birth: 'birth_date',
      address: 'address',
      run: 'run',
    }.entries) {
      final value = map[entry.value];
      if (value != null && value is! String) throw const FormatException();
      final text = value as String? ?? '';
      entry.key.text = text;
    }
    final mode =
        map['address_mode'] ?? (address.text.isEmpty ? 'none' : 'custom');
    if (!const ['none', 'guardian', 'custom'].contains(mode))
      throw const FormatException();
    addressMode.text = mode as String;
  }

  Map<String, Object> get payload => {
    'birth_date': birth.text.trim(),
    'address': addressMode.text == 'custom' ? address.text.trim() : '',
    'address_mode': addressMode.text,
    'run': run.text.trim(),
  };
  void dispose() {
    for (final controller in all) {
      controller.dispose();
    }
  }
}

class StudentIdentityFields extends StatelessWidget {
  const StudentIdentityFields({
    super.key,
    required this.values,
    required this.enabled,
    this.today,
    this.errors = const {},
    this.includeAddress = true,
  });
  final StudentIdentityControllers values;
  final bool enabled;
  final DateTime? today;
  final Map<String, String> errors;
  final bool includeAddress;
  String? _birthError(String? value) {
    final text = value?.trim() ?? '';
    final parsed = DateTime.tryParse(text);
    if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(text) ||
        parsed == null ||
        parsed.year < 1 ||
        parsed.toIso8601String().substring(0, 10) != text) {
      return 'Selecciona la fecha de nacimiento con el calendario.';
    }
    if (today != null && parsed.isAfter(today!))
      return 'La fecha no puede ser futura.';
    return null;
  }

  Future<void> _pickBirth(BuildContext context) async {
    if (!enabled || today == null) return;
    final parsed = DateTime.tryParse(values.birth.text);
    final day = await showDatePicker(
      context: context,
      initialDate: parsed != null && parsed.year >= 1 && !parsed.isAfter(today!)
          ? parsed
          : DateTime(today!.year - 10, today!.month, today!.day),
      firstDate: DateTime(1),
      lastDate: today!,
      initialEntryMode: DatePickerEntryMode.calendarOnly,
      initialDatePickerMode: DatePickerMode.year,
      helpText: 'Fecha de nacimiento',
      cancelText: 'Cancelar',
      confirmText: 'Seleccionar',
    );
    if (context.mounted && day != null) {
      values.birth.text =
          '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      TextFormField(
        key: const ValueKey('student-birth-date'),
        controller: values.birth,
        enabled: enabled,
        readOnly: true,
        enableInteractiveSelection: false,
        showCursor: false,
        onTap: () => _pickBirth(context),
        autovalidateMode: AutovalidateMode.onUserInteraction,
        decoration: InputDecoration(
          labelText: 'Fecha de nacimiento',
          hintText: 'Seleccionar fecha',
          errorText: errors['birth_date'],
          suffixIcon: IconButton(
            tooltip: 'Elegir nacimiento',
            onPressed: !enabled || today == null
                ? null
                : () => _pickBirth(context),
            icon: const Icon(Icons.calendar_month_outlined),
          ),
        ),
        validator: _birthError,
      ),
      const SizedBox(height: 16),
      const Text('El contacto se gestiona en la cuenta del apoderado.'),
      const SizedBox(height: 16),
      TextFormField(
        key: const ValueKey('student-run'),
        controller: values.run,
        enabled: enabled,
        maxLength: 32,
        textCapitalization: TextCapitalization.characters,
        decoration: InputDecoration(
          labelText: 'RUN de la alumna (opcional)',
          hintText: 'Sin puntos o con puntos, incluido DV',
          counterText: '',
          errorText: errors['run'],
        ),
      ),
      if (includeAddress) ...[
        const SizedBox(height: 16),
        StudentAddressFields(values: values, enabled: enabled, errors: errors),
      ],
    ],
  );
}

class StudentAddressFields extends StatelessWidget {
  const StudentAddressFields({
    super.key,
    required this.values,
    required this.enabled,
    this.guardianSelected = true,
    this.errors = const {},
  });
  final StudentIdentityControllers values;
  final bool enabled, guardianSelected;
  final Map<String, String> errors;

  @override
  Widget build(BuildContext context) =>
      ValueListenableBuilder<TextEditingValue>(
        valueListenable: values.addressMode,
        builder: (_, value, _) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            DropdownButtonFormField<String>(
              key: ValueKey('student-address-mode-${value.text}'),
              initialValue: value.text,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: 'Domicilio de la alumna (opcional)',
                errorText: errors['address_mode'],
              ),
              items: [
                const DropdownMenuItem(
                  value: 'none',
                  child: Text('Sin domicilio registrado'),
                ),
                DropdownMenuItem(
                  value: 'guardian',
                  enabled: guardianSelected,
                  child: const Text('Usar el del apoderado principal'),
                ),
                const DropdownMenuItem(
                  value: 'custom',
                  child: Text('Ingresar un domicilio diferente'),
                ),
              ],
              onChanged: !enabled
                  ? null
                  : (mode) {
                      if (mode != null) values.addressMode.text = mode;
                    },
              validator: (mode) => mode == 'guardian' && !guardianSelected
                  ? 'Selecciona el apoderado principal.'
                  : null,
            ),
            if (value.text == 'custom') ...[
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('student-address'),
                controller: values.address,
                enabled: enabled,
                maxLength: 250,
                decoration: InputDecoration(
                  labelText: 'Domicilio diferente',
                  counterText: '',
                  errorText: errors['address'],
                ),
                validator: (text) => text == null || text.trim().isEmpty
                    ? 'Ingresa el domicilio o elige sin domicilio.'
                    : null,
              ),
            ],
            if (value.text == 'guardian')
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text(
                  'Se usará el domicilio del apoderado principal vigente. Si cambia, se usará el nuevo.',
                ),
              ),
          ],
        ),
      );
}

typedef IdentityCandidate = ({int id, String name, String? birth});

class DuplicateReviewState {
  List<IdentityCandidate> candidates = [];
  bool canOverride = false;
  final reason = TextEditingController();
  void clear() {
    candidates = [];
    canOverride = false;
    reason.clear();
  }

  void read(dynamic data) {
    if (data is! Map || data['candidates'] is! List) {
      clear();
      return;
    }
    candidates = [
      for (final item in data['candidates'] as List)
        switch (item) {
          {
            'id': final int id,
            'display_name': final String name,
            'birth_date': final Object? birth,
          }
              when birth == null || birth is String =>
            (id: id, name: name, birth: birth as String?),
          _ => throw const FormatException(),
        },
    ];
    canOverride = data['can_override'] == true;
  }

  Map<String, Object> get payload => candidates.isNotEmpty && canOverride
      ? {'duplicate_review_reason': reason.text.trim()}
      : {};
}

class DuplicateReviewPanel extends StatelessWidget {
  const DuplicateReviewPanel({
    super.key,
    required this.review,
    required this.enabled,
    this.onOpen,
  });
  final DuplicateReviewState review;
  final bool enabled;
  final void Function(int)? onOpen;
  @override
  Widget build(BuildContext context) => review.candidates.isEmpty
      ? const SizedBox.shrink()
      : Card.outlined(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Revisa las fichas existentes',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                for (final candidate in review.candidates)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(candidate.name),
                    subtitle: Text(
                      'Nacimiento: ${candidate.birth ?? 'sin registrar'}',
                    ),
                    trailing: onOpen == null
                        ? null
                        : TextButton(
                            onPressed: enabled
                                ? () => onOpen!(candidate.id)
                                : null,
                            child: const Text('Abrir ficha'),
                          ),
                  ),
                if (review.canOverride) ...[
                  const Text(
                    'Solo crea otra ficha si verificaste que se trata de una persona distinta.',
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    key: const ValueKey('duplicate-review-reason'),
                    controller: review.reason,
                    enabled: enabled,
                    maxLength: 300,
                    decoration: const InputDecoration(
                      labelText: 'Motivo de diferenciación',
                      helperText:
                          'Evita copiar documentos, teléfonos o domicilios.',
                    ),
                    validator: (value) => value == null || value.trim().isEmpty
                        ? 'Explica por qué son personas distintas.'
                        : null,
                  ),
                ] else
                  const Text(
                    'Un RUN ya registrado debe usar la ficha existente. No se permite crear otra con el mismo RUN.',
                  ),
              ],
            ),
          ),
        );
}
