import AdminTokenForm from "../../components/AdminTokenForm";
import SettingsForm from "../../components/SettingsForm";
import SiteHeader from "../../components/SiteHeader";

export const metadata = { title: "Settings · Topple" };

export default function SettingsPage() {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? null;
  return (
    <main className="mx-auto box-border w-full max-w-[1200px] px-4 pb-16 sm:px-8">
      <SiteHeader />
      <h1 className="mb-2 mt-4 text-[32px] font-extrabold tracking-[-0.02em]">Settings</h1>
      <p className="mb-6 mt-0 max-w-[640px] text-muted">
        Choose who pays for the checking, and tune it. These settings live in your browser and apply to papers you check from this device.
      </p>
      <SettingsForm apiUrl={apiUrl} />
      {apiUrl && <AdminTokenForm />}
    </main>
  );
}
