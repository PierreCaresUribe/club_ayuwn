import 'package:flutter/material.dart';

/// Private, optional identity/contact fields for adult accounts.
class AccountIdentityFields extends StatelessWidget {
  const AccountIdentityFields({
    super.key,
    required this.address,
    required this.run,
    required this.enabled,
    this.errors = const {},
  });
  final TextEditingController address, run;
  final bool enabled;
  final Map<String, String> errors;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      TextFormField(
        key: const ValueKey('account-address'),
        controller: address,
        enabled: enabled,
        maxLength: 250,
        decoration: InputDecoration(
          labelText: 'Domicilio (opcional)',
          counterText: '',
          errorText: errors['contact_address'],
        ),
      ),
      const SizedBox(height: 16),
      TextFormField(
        key: const ValueKey('account-run'),
        controller: run,
        enabled: enabled,
        maxLength: 32,
        textCapitalization: TextCapitalization.characters,
        decoration: InputDecoration(
          labelText: 'RUN (opcional)',
          counterText: '',
          hintText: 'Incluye el dígito verificador',
          errorText: errors['run'],
        ),
      ),
    ],
  );
}
