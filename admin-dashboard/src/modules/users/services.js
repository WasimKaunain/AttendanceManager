import api from "@/core/api/axios"; // same axios instance used elsewhere

export const getUsers = async () => {
  const res = await api.get("/users");
  return res.data;
};

export const createUser = async (data) => {
  const res = await api.post("/users", data);
  return res.data;
};

export const updateUser = async (id, data) => {
  const res = await api.patch(`/users/${id}`, data);
  return res.data;
};

export const deleteUser = async (id) => {
  const res = await api.delete(`/users/${id}`);
  return res.data;
};

export const viewUserPassword = async (id, { signal } = {}) => {
  const res = await api.get(`/users/${id}/password`, { signal });
  return res.data;
};
