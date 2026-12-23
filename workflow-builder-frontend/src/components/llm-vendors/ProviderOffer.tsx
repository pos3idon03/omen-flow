import type { ModelInfo, ModelPrice } from '../../types/llmVendors';
import { MEDIA_OPTION_LABELS, usd, valueText } from '../../utils/mediaModels';

/** What the provider charges for an image or video model, and what the model lets an agent choose. */
export default function ProviderOffer({ info }: { info: ModelInfo }) {
  const { options, prices } = info;
  const priced = options.filter((o) => prices.some((p) => o.name in p.when));
  // The quality goes across the table, unless it is all there is.
  const across = priced.length > 1 ? priced.find((o) => o.name === 'quality') : undefined;
  const down = priced.filter((o) => o !== across);

  const rowName = (price: ModelPrice) => down
    .filter((o) => o.name in price.when)
    .map((o) => {
      const text = valueText(price.when[o.name]!);
      return typeof price.when[o.name] === 'boolean' ? `${MEDIA_OPTION_LABELS[o.name]}: ${text}` : text;
    })
    .join(', ') || 'Any';
  const place = (price: ModelPrice, o: ModelInfo['options'][number]) => o.values.findIndex((v) => v === price.when[o.name]);
  const inOrder = [...prices].sort((a, b) => down.reduce((diff, o) => diff || place(a, o) - place(b, o), 0));
  const rows = [...new Set(inOrder.map(rowName))];
  const columns = across ? across.values.filter((v) => prices.some((p) => p.when[across.name] === v)) : [undefined];
  const cell = (row: string, column: (typeof columns)[number]) => {
    const price = prices.find((p) => rowName(p) === row && (!across || p.when[across.name] === column));
    return price ? usd(price.usd) : '-';
  };

  return (
    <div className="space-y-3 text-sm text-ink-muted">
      {prices.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left tabular-nums">
            <caption className="pb-1 text-left font-medium">Price per {prices[0].unit}, set by the provider</caption>
            <thead>
              <tr className="border-b border-line-strong text-xs text-ink-subtle">
                <th scope="col" className="py-1 pr-4 font-medium">
                  {down.map((o) => MEDIA_OPTION_LABELS[o.name]).join(', ') || 'Options'}
                </th>
                {columns.map((column) => (
                  <th key={String(column)} scope="col" className="py-1 pr-4 font-medium">
                    {across && column !== undefined ? `${MEDIA_OPTION_LABELS[across.name]}: ${valueText(column)}` : 'Price'}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row} className="border-b border-line last:border-0">
                  <th scope="row" className="py-1 pr-4 font-normal">{row}</th>
                  {columns.map((column) => (
                    <td key={String(column)} className="py-1 pr-4 text-ink">{cell(row, column)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {options.length > 0 && (
        <div>
          <p className="font-medium">Each agent can choose</p>
          <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-xs">
            {options.map((o) => (
              <div key={o.name} className="contents">
                <dt className="text-ink-subtle">{MEDIA_OPTION_LABELS[o.name]}</dt>
                <dd className="break-words">{o.values.map(valueText).join(', ')}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </div>
  );
}
