import { Navigate, Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { HomePage } from "./pages/HomePage";
import { AboutSection } from "./pages/settings/AboutSection";
import { AccessTokensSection } from "./pages/settings/AccessTokensSection";
import { LanguageSection } from "./pages/settings/LanguageSection";
import { SettingsPage } from "./pages/settings/SettingsPage";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="/settings" element={<SettingsPage />}>
          <Route index element={<Navigate to="language" replace />} />
          <Route path="language" element={<LanguageSection />} />
          <Route path="tokens" element={<AccessTokensSection />} />
          <Route path="about" element={<AboutSection />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
