-- Subscription-gated Agrythm farmer consultation.
create table if not exists farmer_subscriptions (
  farmer_id text primary key,
  status text not null default 'inactive' check (status in ('inactive','active','expired','paused')),
  plan_name text not null default '',
  started_at timestamptz,
  expires_at timestamptz,
  consultation_limit integer,
  consultations_used integer not null default 0,
  payment_reference text not null default '',
  source text not null default 'admin',
  updated_at timestamptz not null default now()
);
create table if not exists consultation_plans (
  plan_id text primary key,
  name text not null,
  price_inr integer not null,
  consultation_limit integer not null,
  active boolean not null default true
);
insert into consultation_plans(plan_id, name, price_inr, consultation_limit) values
  ('starter', 'Starter', 100, 10),
  ('standard', 'Standard', 150, 18),
  ('pro', 'Pro', 250, 35)
on conflict (plan_id) do nothing;
create table if not exists farmer_consultations (
  consultation_id uuid primary key default gen_random_uuid(),
  farmer_id text not null,
  question text not null,
  answer text not null default '',
  status text not null check (status in ('answered','needs_review','unavailable','blocked')),
  model text not null default '',
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  cost_usd numeric(12,8) not null default 0,
  created_at timestamptz not null default now()
);
create index if not exists farmer_consultations_farmer_created on farmer_consultations(farmer_id, created_at desc);
