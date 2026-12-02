import AdminTokenForm from "../../components/AdminTokenForm";
import SettingsForm from "../../components/SettingsForm";
import SiteHeader from "../../components/SiteHeader";
import { LEDE, PAGE, PAGE_TITLE } from "../../lib/styles";

export const metadata = { title: "Settings · Topple" };

export default function SettingsPage() {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? null;
  return (
    <main className={`${PAGE} pb-16`}>
      <SiteHeader />
      <h1 className={PAGE_TITLE}>Settings</h1>
      <p className={`${LEDE} mb-8`}>
        Choose who pays for the checking, and tune it. These settings live in your browser and apply to papers you check from this device.
      </p>
      <SettingsForm apiUrl={apiUrl} />
      {apiUrl && <AdminTokenForm />}
    </main>
  );
}
