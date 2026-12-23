import { expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import FromTo from '../components/approvals/FromTo';
import { approvalRow } from './approvalRow';

const show = (over: Parameters<typeof approvalRow>[0]) => {
  render(<FromTo approval={approvalRow(over)} />);
  return screen.getAllByRole('definition').map((line) => line.textContent);
};

it('labels both lines', () => {
  show({});
  expect(screen.getAllByRole('term').map((term) => term.textContent)).toEqual(['From', 'To']);
});

it.each([
  ['a name and an address', 'Maria P.', 'maria@company.com', 'Maria P. · maria@company.com'],
  ['only a name', ' Maria P. ', '  ', 'Maria P.'],
  ['only an address', '  ', 'maria@company.com', 'maria@company.com'],
  ['an address as the name', 'Maria@company.com', 'maria@company.com', 'maria@company.com'],
  ['nothing', null, null, 'Unknown sender'],
  ['nothing, from an older server', null, undefined, 'Unknown sender'],
  ['a character that cannot be seen', 'Maria\u202E', null, 'Maria[U+202E]'],
  ['markup', '<b>[Maria](https://evil.example)</b>', null, '<b>[Maria](https://evil.example)</b>'],
])('says from whom it is with %s', (_what, requested_by_name, requested_by_email, text) => {
  expect(show({ requested_by_name, requested_by_email })[0]).toBe(text);
});

it('writes to the address, and to nothing that is hidden in it', () => {
  show({ requested_by_email: 'maria@company.com?bcc=eve@evil.example' });
  expect(screen.getByRole('link')).toHaveAttribute('href', 'mailto:maria@company.com%3Fbcc%3Deve%40evil.example');
});

it.each([
  [{ operational_role_name: 'Invoice Expenses Approver' }, 'Invoice Expenses Approver'],
  [{ operational_role_name: ' ' }, 'The chosen role'],
  [{ operational_role_name: null, operational_role_id: null }, 'Anyone with the Builder role'],
])('says to whom it goes (%j)', (over, text) => {
  expect(show(over)[1]).toBe(text);
});
