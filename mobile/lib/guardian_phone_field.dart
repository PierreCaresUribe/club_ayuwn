import 'package:flutter/material.dart';

String guardianPhonePayload(String text) {
  text = text.trim();
  return text.startsWith('+') ? text : '+569$text';
}

String guardianPhoneDisplay(String text) =>
    text.startsWith('+569') ? text.substring(4) : text;

class GuardianPhoneField extends StatelessWidget {
  const GuardianPhoneField({
    super.key,
    required this.controller,
    required this.enabled,
    this.error,
  });
  final TextEditingController controller;
  final bool enabled;
  final String? error;
  @override
  Widget build(BuildContext context) =>
      ValueListenableBuilder<TextEditingValue>(
        valueListenable: controller,
        builder: (_, value, _) => TextFormField(
          key: const ValueKey('guardian-contact-phone'),
          controller: controller,
          enabled: enabled,
          keyboardType: TextInputType.phone,
          maxLength: 64,
          decoration: InputDecoration(
            labelText: 'Celular del apoderado',
            counterText: '',
            floatingLabelBehavior: FloatingLabelBehavior.always,
            prefixText: value.text.trimLeft().startsWith('+') ? null : '+56 9 ',
            hintText: '1234 5678',
            errorText: error,
            helperText: 'Otro país: ingresa el número completo con +.',
          ),
          validator: (value) {
            final text = (value ?? '').replaceAll(RegExp(r'[ ()-]'), '');
            if (text.isEmpty) return 'Registra el celular del apoderado.';
            if (!RegExp(r'^(?:[0-9]{8}|\+[1-9][0-9]{6,14})$').hasMatch(text)) {
              return 'Ingresa 8 dígitos o el número completo con +.';
            }
            return null;
          },
        ),
      );
}
