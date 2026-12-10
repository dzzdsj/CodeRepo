export interface AuthState {
  token: string
}

export interface UserInfo {
  id: number
  username: string
  role: string
  status: string
}

export interface LoginResult {
  token_type: string
  access_token: string
  user: UserInfo
}
