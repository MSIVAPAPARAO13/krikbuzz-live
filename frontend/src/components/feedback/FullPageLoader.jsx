import LoadingSpinner from "./LoadingSpinner.jsx";

export default function FullPageLoader({ label = "Loading Krikbuzz Live..." }) {
  return (
    <div className="d-flex align-items-center justify-content-center py-5 my-4">
      <LoadingSpinner label={label} size="md" />
    </div>
  );
}
