import { apiRequest } from './api';

export type User = {
  id: string;
  email: string;
  username: string;
  display_name: string;
  accounts: { provider: 'lichess'; username: string }[];
};

export async function currentUser() {
  const { user } = await apiRequest<{ user: User | null }>('/api/auth/me');
  return user;
}
