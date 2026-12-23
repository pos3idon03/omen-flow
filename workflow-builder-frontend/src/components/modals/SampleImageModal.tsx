import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { makeSampleImage } from '../../api/llm';
import { useModelInfo } from '../../hooks/useModelInfo';
import type { LLMConfigResponse, SampleImageResponse } from '../../types/llm';
import { isLost, LOST_REQUEST } from '../../utils/failedRequest';
import { mediaValues, priceText, usd } from '../../utils/mediaModels';
import Button from '../shared/Button';
import Modal from '../shared/Modal';
import ModelImage from '../shared/ModelImage';
import SaveError from '../shared/SaveError';

interface SampleImageModalProps {
  config: LLMConfigResponse;
  /** The price in the vendor entry, for a vendor that publishes none. */
  entryPrice?: number | null;
  onClose: () => void;
}

/** Makes one image to see that a config works. It costs money, so it says how much and waits for a yes. */
export default function SampleImageModal({ config, entryPrice, onClose }: SampleImageModalProps) {
  const { info } = useModelInfo(true, config.vendor_name, 'image', config.name);
  const [making, setMaking] = useState(false);
  const [error, setError] = useState('');
  const [sample, setSample] = useState<SampleImageResponse | null>(null);
  const price = priceText('image', info, mediaValues(info), entryPrice);

  const make = async () => {
    setMaking(true);
    setError('');
    try {
      setSample(await makeSampleImage(config.id));
    } catch (err) {
      setError(isLost(err) ? LOST_REQUEST : (err as Error).message);
    } finally {
      setMaking(false);
    }
  };

  return (
    <Modal open onClose={onClose} title="Make a sample">
      <div className="space-y-4 text-sm text-ink-muted">
        <p className="break-words">
          <span className="font-medium text-ink">{config.vendor_name} / {config.name}</span>
          {!sample && ' makes one image with its cheapest options. You pay for it.'}
        </p>
        {sample && <ModelImage src={sample.image} alt={`Sample of ${config.name}`} />}
        <p role="status">
          {sample
            ? `${sample.cost_usd === null ? 'The provider did not say what it cost.' : `It cost ${usd(sample.cost_usd)}.`} It took ${(sample.latency_ms / 1000).toFixed(1)} seconds.`
            : making ? 'Making the image... If you close this now, you still pay for it but do not see it.'
              : info === undefined ? 'Looking up the price...'
                : price ? `${price}.` : 'The price is not known.'}
        </p>
        <SaveError text={error} />
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>{sample ? 'Close' : 'Cancel'}</Button>
          {!sample && (
            <Button onClick={make} disabled={making || info === undefined}>
              {making && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
              Make one image
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
