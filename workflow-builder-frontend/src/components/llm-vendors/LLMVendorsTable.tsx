import { Edit2, Trash2 } from 'lucide-react';
import { useCanBuild } from '../../hooks/useRole';
import Button from '../shared/Button';
import BrandIcon from '../shared/BrandIcon';
import SortableHeader from '../shared/SortableHeader';
import { MODALITY_OPTIONS, type LLMVendorResponse } from '../../types/llmVendors';
import { usd } from '../../utils/mediaModels';
import type { SortDirection } from '../../hooks/useTableSort';

interface LLMVendorsTableProps {
  vendors: LLMVendorResponse[];
  onEdit: (vendor: LLMVendorResponse) => void;
  onDelete: (vendor: LLMVendorResponse) => void;
  sortKey: string;
  sortDirection: SortDirection;
  onSort: (key: string) => void;
}

function formatCost(value: number): string {
  return `$${value.toFixed(6)}`;
}

export default function LLMVendorsTable({
  vendors,
  onEdit,
  onDelete,
  sortKey,
  sortDirection,
  onSort,
}: LLMVendorsTableProps) {
  const canBuild = useCanBuild();
  return (
    <div className="overflow-x-auto">
      <table className="table-cards w-full text-sm text-left">
        <thead>
          <tr className="border-b border-line text-ink-subtle text-xs">
            <SortableHeader label="Vendor" sortKey="vendor_name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            <SortableHeader label="Model" sortKey="model_name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            <SortableHeader label="Modality" sortKey="modality" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            <SortableHeader label="Input Cost / 1M Tokens" sortKey="input_cost_per_million_tokens" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            <SortableHeader label="Output Cost / 1M Tokens" sortKey="output_cost_per_million_tokens" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            <SortableHeader label="Cached Input Cost / 1M Tokens" sortKey="cached_input_cost_per_million_tokens" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
            {canBuild && <th className="py-3 px-4">Actions</th>}
          </tr>
        </thead>
        <tbody>
          {vendors.map((vendor) => (
            <tr
              key={vendor.id}
              className="border-b border-line hover:bg-surface-sunken/60 transition-colors"
            >
              <td className="py-3 px-4 text-ink font-medium">
                <span className="flex items-center gap-2">
                  <BrandIcon vendor={vendor.vendor_name} size={16} className="shrink-0 opacity-80" />
                  {vendor.vendor_name}
                </span>
              </td>
              <td className="py-3 px-4 text-ink-muted">{vendor.model_name}</td>
              <td className="py-3 px-4 text-ink-muted">
                {MODALITY_OPTIONS.find((o) => o.value === vendor.modality)?.label}
              </td>
              {vendor.modality === 'image' || vendor.modality === 'video' ? (
                <td colSpan={3} className="py-3 px-4 text-ink-muted">
                  {vendor.price_per_unit == null
                    ? vendor.free_test ? 'Set by provider' : 'Not known'
                    : `${usd(vendor.price_per_unit)} / ${vendor.modality === 'image' ? 'image' : 'second'}`}
                </td>
              ) : <>
              <td className="py-3 px-4 text-ink-muted">{formatCost(vendor.input_cost_per_million_tokens)}</td>
              <td className="py-3 px-4 text-ink-muted">{formatCost(vendor.output_cost_per_million_tokens)}</td>
              <td className="py-3 px-4 text-ink-muted">
                {vendor.cached_input_cost_per_million_tokens == null
                  ? 'Same as input'
                  : formatCost(vendor.cached_input_cost_per_million_tokens)}
              </td>
              </>}
              {canBuild && (
                <td className="py-3 px-4">
                  <div className="flex gap-2">
                    <Button size="sm" variant="ghost" onClick={() => onEdit(vendor)} aria-label={`Edit ${vendor.vendor_name} ${vendor.model_name}`}>
                      <Edit2 size={12} />
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => onDelete(vendor)} aria-label={`Delete ${vendor.vendor_name} ${vendor.model_name}`}>
                      <Trash2 size={12} />
                    </Button>
                  </div>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
