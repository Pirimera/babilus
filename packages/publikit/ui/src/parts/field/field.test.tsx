import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Field, FieldDescription, FieldError, FieldLabel } from './field';
import { Input } from '../input';
import { NumberInput } from '../number-input';

describe('Field', () => {
  it('links label, description and error to the control', () => {
    render(
      <Field invalid>
        <FieldLabel>Email</FieldLabel>
        <Input type="email" />
        <FieldDescription>Work address</FieldDescription>
        <FieldError match>Enter a valid email</FieldError>
      </Field>,
    );

    const input = screen.getByLabelText('Email');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveAccessibleDescription(/Work address/);
    expect(input).toHaveAccessibleDescription(/Enter a valid email/);
  });

  it('wires composite controls without explicit ids', () => {
    render(
      <Field>
        <FieldLabel>Quantity</FieldLabel>
        <NumberInput value={3} />
      </Field>,
    );

    expect(screen.getByLabelText('Quantity')).toHaveValue('3');
    expect(screen.getByLabelText('Quantity')).not.toHaveAttribute('aria-invalid', 'true');
  });
});
