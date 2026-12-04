-- Synthetic sample claims. Facilities, insurers and member numbers are invented.
-- created_at is backdated so the newest-first list has something to sort.
INSERT INTO claims (facility, insurer, member_number, amount_kes, status, created_at, updated_at) VALUES
    ('Riverside Medical Centre',   'Savannah Health Assurance', 'MB-100234', 12500.00, 'paid',      now() - interval '9 days', now() - interval '3 days'),
    ('Nyali Family Clinic',        'Tumaini Medical Cover',     'MB-100871', 3400.50,  'approved',  now() - interval '8 days', now() - interval '2 days'),
    ('Thika Road Health Centre',   'Rafiki Insurance',          'MB-101455', 27800.00, 'submitted', now() - interval '7 days', now() - interval '7 days'),
    ('Kisumu Lakeview Clinic',     'Mwangaza Assurance',        'MB-102090', 980.00,   'rejected',  now() - interval '6 days', now() - interval '5 days'),
    ('Eldoret Town Dispensary',    'Savannah Health Assurance', 'MB-102633', 15200.75, 'submitted', now() - interval '5 days', now() - interval '5 days'),
    ('Westlands Care Centre',      'Pamoja Health Cover',       'MB-103118', 46000.00, 'approved',  now() - interval '4 days', now() - interval '1 day'),
    ('Nakuru Hilltop Clinic',      'Tumaini Medical Cover',     'MB-103542', 7650.25,  'paid',      now() - interval '3 days', now() - interval '1 day'),
    ('Mombasa Coast Medical Centre','Rafiki Insurance',         'MB-104007', 2310.00,  'submitted', now() - interval '2 days', now() - interval '2 days'),
    ('Kericho Highlands Clinic',   'Mwangaza Assurance',        'MB-104560', 18900.00, 'submitted', now() - interval '1 day',  now() - interval '1 day');
