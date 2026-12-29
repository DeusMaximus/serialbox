import { Navigate, Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { HomePage } from "./pages/HomePage";
import { ItemFormPage } from "./pages/devices/form";
import { ItemPage } from "./pages/devices/item";
import { DeviceListPage, SearchPage } from "./pages/devices/lists";
import { OrderEditPage } from "./pages/orders/edit";
import { AddLinesPage, LineEditPage } from "./pages/orders/lines";
import { NewOrderPage } from "./pages/orders/new";
import { OrderPage, OrdersList } from "./pages/orders/view";
import { PeopleList, PersonFormPage, PersonPage } from "./pages/records/people";
import { PlaceFormPage, PlacePage, PlacesList } from "./pages/records/places";
import { ProductFormPage, ProductPage, ProductsList } from "./pages/records/products";
import { SupplierFormPage, SupplierPage, SuppliersList } from "./pages/records/suppliers";
import { AboutSection } from "./pages/settings/AboutSection";
import { AccessTokensSection } from "./pages/settings/AccessTokensSection";
import { LanguageSection } from "./pages/settings/LanguageSection";
import { SettingsPage } from "./pages/settings/SettingsPage";
import { TagsSection } from "./pages/settings/TagsSection";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="/systems" element={<DeviceListPage key="systems" entry="systems" />} />
        <Route path="/phones-tablets" element={<DeviceListPage key="phones" entry="phones_tablets" />} />
        <Route path="/parts" element={<DeviceListPage key="parts" entry="parts" />} />
        <Route path="/accessories" element={<DeviceListPage key="accessories" entry="accessories" />} />
        <Route path="/expansions" element={<DeviceListPage key="expansions" entry="expansions" />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/items/new" element={<ItemFormPage key="new" editing={false} />} />
        <Route path="/items/:id" element={<ItemPage />} />
        <Route path="/items/:id/edit" element={<ItemFormPage key="edit" editing />} />
        <Route path="/orders" element={<OrdersList />} />
        <Route path="/orders/new" element={<NewOrderPage />} />
        <Route path="/orders/:id" element={<OrderPage />} />
        <Route path="/orders/:id/edit" element={<OrderEditPage />} />
        <Route path="/orders/:id/add-lines" element={<AddLinesPage />} />
        <Route path="/orders/:id/lines/:lineId" element={<LineEditPage />} />
        <Route path="/locations" element={<PlacesList />} />
        <Route path="/locations/new" element={<PlaceFormPage key="new" editing={false} />} />
        <Route path="/locations/:id" element={<PlacePage />} />
        <Route path="/locations/:id/edit" element={<PlaceFormPage key="edit" editing />} />
        <Route path="/people" element={<PeopleList />} />
        <Route path="/people/new" element={<PersonFormPage key="new" editing={false} />} />
        <Route path="/people/:id" element={<PersonPage />} />
        <Route path="/people/:id/edit" element={<PersonFormPage key="edit" editing />} />
        <Route path="/products" element={<ProductsList />} />
        <Route path="/products/new" element={<ProductFormPage key="new" editing={false} />} />
        <Route path="/products/:id" element={<ProductPage />} />
        <Route path="/products/:id/edit" element={<ProductFormPage key="edit" editing />} />
        <Route path="/suppliers" element={<SuppliersList />} />
        <Route path="/suppliers/new" element={<SupplierFormPage key="new" editing={false} />} />
        <Route path="/suppliers/:id" element={<SupplierPage />} />
        <Route path="/suppliers/:id/edit" element={<SupplierFormPage key="edit" editing />} />
        <Route path="/settings" element={<SettingsPage />}>
          <Route index element={<Navigate to="language" replace />} />
          <Route path="language" element={<LanguageSection />} />
          <Route path="tags" element={<TagsSection />} />
          <Route path="tokens" element={<AccessTokensSection />} />
          <Route path="about" element={<AboutSection />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
