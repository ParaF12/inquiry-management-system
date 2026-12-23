import { useEffect, useState } from 'react'
import { useInquiries } from '@/lib/hooks'
import { InquiryFiltersBar, InquiryTable } from '@/features/inquiries/InquiryTable'
import { PageHeader } from '@/components/shared'

export function MyInquiriesPage() {
  const [status, setStatus] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchInput), 400)
    return () => clearTimeout(t)
  }, [searchInput])

  const query = useInquiries({
    status: status || undefined,
    search: search || undefined,
    page_size: 100,
  })

  return (
    <div>
      <PageHeader title="My Inquiries" description="All inquiries you've raised." />
      <InquiryFiltersBar
        status={status}
        onStatus={setStatus}
        search={searchInput}
        onSearch={setSearchInput}
      />
      <InquiryTable
        query={query}
        detailBase="/portal/inquiries"
        emptyTitle="No inquiries found"
        emptyDescription="Try adjusting your filters, or create a new inquiry."
      />
    </div>
  )
}
