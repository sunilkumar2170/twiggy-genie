import { create } from "zustand";
export const useCity = create<{ city: string; set: (city: string) => void }>(
  (set) => ({ city: "Bengaluru", set: (city) => set({ city }) }),
);
