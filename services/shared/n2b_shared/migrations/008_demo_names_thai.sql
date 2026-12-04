-- Demo accounts get the Thai names shown on the login page. Only names still at the old English default are changed.
UPDATE users SET display_name = 'สมชาย' WHERE email = 'admin@betimes.local' AND display_name = 'Somchai Admin';
UPDATE users SET display_name = 'นิดา' WHERE email = 'user@betimes.local' AND display_name = 'Nida Analyst';
UPDATE users SET display_name = 'อาทิตย์' WHERE email = 'viewer@betimes.local' AND display_name = 'Arthit Executive';
UPDATE users SET display_name = 'ภูมิ' WHERE email = 'reviewer@betimes.local' AND display_name = 'Phum Reviewer';
