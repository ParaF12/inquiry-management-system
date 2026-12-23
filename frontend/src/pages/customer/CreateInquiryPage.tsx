import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { apiErrorMessage } from '@/lib/api'
import { useCreateInquiry, useInquiryCategories, useInquiryPriorities } from '@/lib/hooks'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectItem } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { PageHeader } from '@/components/shared'

const schema = z.object({
  subject: z.string().min(3, 'Subject must be at least 3 characters').max(255),
  description: z.string().min(10, 'Please describe your issue (min 10 characters)').max(10000),
  category: z.string().optional(),
  priority: z.string().optional(),
  language: z.string().optional(),
})
type Form = z.infer<typeof schema>

export function CreateInquiryPage() {
  const navigate = useNavigate()
  const create = useCreateInquiry()
  const { data: categories } = useInquiryCategories()
  const { data: priorities } = useInquiryPriorities()
  const [error, setError] = useState<string | null>(null)

  const { register, handleSubmit, formState } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { language: 'en' },
  })

  const onSubmit = (data: Form) => {
    setError(null)
    create.mutate(
      {
        subject: data.subject,
        description: data.description,
        language: data.language || undefined,
        category: data.category || null,
        priority: data.priority || null,
      },
      {
        onSuccess: (inq) => navigate(`/portal/inquiries/${inq.id}`),
        onError: (e) => setError(apiErrorMessage(e)),
      },
    )
  }

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="New inquiry" description="Describe your issue and our team will get back to you." />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Inquiry details</CardTitle>
          <CardDescription>Fields marked * are required.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
            {error && (
              <Alert variant="destructive">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="subject">Subject *</Label>
              <Input id="subject" placeholder="Brief summary of your issue" {...register('subject')} />
              {formState.errors.subject && (
                <p className="text-xs text-destructive">{formState.errors.subject.message}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="description">Description *</Label>
              <Textarea
                id="description"
                rows={6}
                placeholder="What happened? Steps to reproduce, error messages, etc."
                {...register('description')}
              />
              {formState.errors.description && (
                <p className="text-xs text-destructive">{formState.errors.description.message}</p>
              )}
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label>Category</Label>
                <Select {...register('category')} defaultValue="">
                  <SelectItem value="">No category</SelectItem>
                  {(categories ?? []).map((c) => (
                    <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label>Priority</Label>
                <Select {...register('priority')} defaultValue="">
                  <SelectItem value="">Default</SelectItem>
                  {(priorities ?? []).map((p) => (
                    <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>
                  ))}
                </Select>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => navigate('/portal/inquiries')}>
                Cancel
              </Button>
              <Button type="submit" disabled={create.isPending || formState.isSubmitting}>
                {create.isPending ? 'Submitting…' : 'Submit inquiry'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
