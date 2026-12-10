import type { Metadata } from 'next'
import { ShelterDirectoryScreen } from '@/screens/shelter-directory/ShelterDirectoryScreen'

export const metadata: Metadata = { title: '보호소 | RE:봄' }

export default function SheltersPage() {
  return <ShelterDirectoryScreen />
}
