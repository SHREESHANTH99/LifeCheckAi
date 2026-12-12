import type { WaterPrediction } from '@/types/water';

export function WaterRiskSummary({ prediction }: { prediction: WaterPrediction }) {
  const drivers = (prediction.shap_drivers ?? []).slice(0, 3);
  const scale = Math.max(0.01, ...drivers.map(driver => Math.abs(driver.impact)));
  return (
    <section className="space-y-3">
      <div>
        <h3 className="text-sm font-semibold">Next-observed-year chemical risk</h3>
        <p className="mt-1 text-sm">{prediction.deterioration_risk_prob == null
          ? 'Forecast unavailable'
          : `${Math.round(prediction.deterioration_risk_prob * 100)}%`}</p>
        {!!drivers.length && (
          <ul aria-label="Largest model impacts in log odds" className="mt-2 space-y-2">
            {drivers.map(driver => (
              <li key={driver.feature}>
                <div className="flex justify-between gap-2 text-xs">
                  <span>{driver.feature.replaceAll('_', ' ')}</span>
                  <span>{driver.impact > 0 ? '+' : ''}{driver.impact.toFixed(2)}</span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-white/10" aria-hidden>
                  <div className={`h-full rounded-full ${driver.direction === 'increases_risk' ? 'bg-red-400' : 'bg-green-400'}`}
                    style={{ width: `${Math.abs(driver.impact) / scale * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
