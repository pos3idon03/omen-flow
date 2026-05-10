import Dropdown from './Dropdown';
import type { DropdownOption } from './Dropdown';

interface SelectProps {
  label?: string;
  options: { value: string; label: string }[];
  value?: string;
  onChange?: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  loading?: boolean;
  className?: string;
  id?: string;
}

export default function Select({
  label,
  options,
  value,
  onChange,
  placeholder,
  disabled,
  loading,
  className,
}: SelectProps) {
  const mapped: DropdownOption[] = options.map((o) => ({
    value: o.value,
    label: o.label,
  }));

  return (
    <Dropdown
      label={label}
      options={mapped}
      value={value ?? null}
      onChange={onChange ?? (() => {})}
      placeholder={placeholder}
      disabled={disabled}
      loading={loading}
      className={className}
    />
  );
}
