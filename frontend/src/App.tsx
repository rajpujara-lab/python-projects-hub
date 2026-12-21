import { Link, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import Protected from "./components/Protected";
import AdminPage from "./pages/admin/AdminPage";
import { Login, Register } from "./pages/Auth";
import BookFlight from "./pages/BookFlight";
import Checkout from "./pages/Checkout";
import FlightResults from "./pages/FlightResults";
import Home from "./pages/Home";
import HotelDetail from "./pages/HotelDetail";
import HotelResults from "./pages/HotelResults";
import Profile from "./pages/Profile";
import SharedTrip from "./pages/SharedTrip";
import TripDetail from "./pages/TripDetail";
import Trips from "./pages/Trips";
import Treks from "./pages/Treks";

function NotFound() {
  return (
    <div className="py-20 text-center">
      <p className="text-5xl font-extrabold text-slate-300">404</p>
      <p className="mt-2 text-slate-600">We couldn't find that page.</p>
      <Link to="/" className="mt-4 inline-block font-semibold text-sky-700 hover:underline">
        Back to search
      </Link>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route path="/shared/:token" element={<SharedTrip />} />
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="login" element={<Login />} />
        <Route path="register" element={<Register />} />
        <Route path="flights" element={<FlightResults />} />
        <Route path="flights/multi" element={<FlightResults multi />} />
        <Route path="hotels" element={<HotelResults />} />
        <Route path="hotels/:id" element={<HotelDetail />} />
        <Route path="treks" element={<Treks />} />
        <Route path="book" element={<Protected><BookFlight /></Protected>} />
        <Route path="checkout/:id" element={<Protected><Checkout /></Protected>} />
        <Route path="trips" element={<Protected><Trips /></Protected>} />
        <Route path="trips/:id" element={<Protected><TripDetail /></Protected>} />
        <Route path="profile" element={<Protected><Profile /></Protected>} />
        <Route path="admin/*" element={<Protected admin><AdminPage /></Protected>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
