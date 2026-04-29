create extension if not exists pgcrypto;

create table if not exists realtors (
    id uuid primary key default gen_random_uuid(),
    full_name text not null,
    business_name text,
    bio text,
    email text not null unique,
    phone text,
    calendly_link text,
    twilio_account_sid text,
    twilio_auth_token text,
    twilio_phone_number text,
    notification_email text,
    lead_webhook_token text not null unique,
    inbound_email_address text not null unique,
    automation_paused boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists leads (
    id uuid primary key default gen_random_uuid(),
    realtor_id uuid not null references realtors(id) on delete cascade,
    name text,
    phone text,
    email text,
    message text,
    source text not null default 'webhook',
    state text not null default 'NEW_LEAD',
    intent text not null default 'unknown',
    budget numeric(12,2),
    timeline text,
    location text,
    score int not null default 0,
    reply_count int not null default 0,
    booked boolean not null default false,
    booked_at timestamptz,
    booking_source text,
    hot boolean not null default false,
    opted_out boolean not null default false,
    manual_takeover boolean not null default false,
    current_stage text not null default 'ENGAGE',
    last_inbound_at timestamptz,
    last_outbound_at timestamptz,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists conversations (
    id uuid primary key default gen_random_uuid(),
    lead_id uuid not null references leads(id) on delete cascade,
    channel text not null,
    direction text not null,
    body text not null,
    external_message_id text,
    delivery_status text not null default 'logged',
    created_at timestamptz not null default now()
);

create table if not exists followups (
    id uuid primary key default gen_random_uuid(),
    lead_id uuid not null references leads(id) on delete cascade,
    status text not null default 'PENDING',
    send_at timestamptz not null,
    body text not null,
    channel text not null,
    sequence_number int not null,
    sent_at timestamptz,
    created_at timestamptz not null default now()
);

alter table realtors add column if not exists calendly_link text;
alter table realtors add column if not exists twilio_account_sid text;
alter table realtors add column if not exists twilio_auth_token text;
alter table realtors add column if not exists twilio_phone_number text;
alter table realtors add column if not exists notification_email text;
alter table realtors add column if not exists inbound_email_address text;
alter table realtors add column if not exists automation_paused boolean not null default false;
alter table leads add column if not exists booked_at timestamptz;
alter table leads add column if not exists booking_source text;
alter table leads add column if not exists manual_takeover boolean not null default false;
alter table leads add column if not exists current_stage text not null default 'ENGAGE';
alter table conversations add column if not exists delivery_status text not null default 'logged';

create index if not exists idx_leads_realtor_id on leads(realtor_id);
create index if not exists idx_leads_phone on leads(phone);
create index if not exists idx_leads_email on leads(email);
create index if not exists idx_leads_state on leads(state);
create index if not exists idx_conversations_lead_id on conversations(lead_id);
create index if not exists idx_followups_lead_id on followups(lead_id);
create index if not exists idx_followups_status on followups(status);
create index if not exists idx_followups_send_at on followups(send_at);
