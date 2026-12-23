import { Link } from "react-router-dom";

import PageHeader from "../components/common/PageHeader.jsx";
import SeoHead from "../seo/SeoHead.jsx";

export default function NotFoundPage() {
  return (
    <>
      <SeoHead
        title="Page Not Found"
        description="The requested page could not be found."
        noindex
      />

      <PageHeader
        title="Page not found"
        subtitle="The page you requested does not exist or has moved."
      />
      <Link to="/" className="btn btn-kb-primary">
        Return Home
      </Link>
    </>
  );
}
