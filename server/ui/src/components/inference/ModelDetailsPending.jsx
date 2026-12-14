import Callout from '../primitives/Callout.jsx';

export default function ModelDetailsPending({ className }) {
    return (
        <div className={className} data-testid="inference-details-pending">
            <Callout tone="info" description={"Model settings show once this model's details are available."} />
        </div>
    );
}
