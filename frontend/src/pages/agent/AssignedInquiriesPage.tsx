import { useState } from 'react'
import { useAuth } from '@/lib/auth'
import { useInquiries } from '@/lib/hooks'
import { InquiryFiltersBar, InquiryTable } from '@/features/inquiries/InquiryTable'
import { PageHeader } from '@/components/shared'

export function AssignedInquiriesPage() {
  const { user } = useAuth()
  const [status, setStatus] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [debounced, setDebounced] = useState('')
  // simple debounce
  const onSearch = (v: string) => {
    setSearchInput(v)
    setTimeout(() => setDebounced(v), 400)
  }

  const query = useInquiries(
    {
      assigned_agent: user?.id,
      status: status || undefined,
      search: debounced || undefined,
      page_size: 100,
    },
    !!user?.id,
  )

  return (
    <div>
      <PageHeader title="Assigned Inquiries" description="Inquiries assigned to you." />
      <InquiryFiltersBar status={status} onStatus={setStatus} search={searchInput} onSearch={onSearch} />
      <InquiryTable
        query={query}
        detailBase="/workspace/inquiries"
        showCustomer
        emptyTitle="Nothing assigned to you"
        emptyDescription="Inquiries routed to you will appear here."
      />
    </div>
  )
}
