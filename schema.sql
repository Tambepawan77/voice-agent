DROP TABLE IF EXISTS schedule, call_responses, waiting_list, visits, technicians, customers;
CREATE TABLE customers (id INT PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL,
  do_not_call BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE technicians (id INT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE visits (id INT PRIMARY KEY, customer_id INT REFERENCES customers, appliance TEXT,
  visit_date DATE NOT NULL, slot TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'booked');
CREATE TABLE waiting_list (id INT PRIMARY KEY, customer_id INT REFERENCES customers,
  appliance TEXT, slot TEXT NOT NULL, filled BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE call_responses (id SERIAL PRIMARY KEY, visit_id INT REFERENCES visits,
  attempt INT, key_pressed TEXT, outcome TEXT, at TIMESTAMPTZ DEFAULT now());
CREATE TABLE schedule (id SERIAL PRIMARY KEY, technician_id INT REFERENCES technicians,
  visit_date DATE NOT NULL, slot TEXT CHECK (slot IN ('morning','noon','afternoon','evening')),
  visit_id INT UNIQUE REFERENCES visits, waiting_id INT UNIQUE REFERENCES waiting_list,
  state TEXT NOT NULL,
  UNIQUE (technician_id, visit_date, slot));  -- no double booking

INSERT INTO customers (id, name, phone) SELECT i, 'Customer ' || i, 'MOCK-' || i FROM generate_series(1,14) i;
INSERT INTO technicians VALUES (1,'Ravi'), (2,'Sunil'), (3,'Imran');
INSERT INTO visits (id, customer_id, appliance, visit_date, slot)
  SELECT i, i, (ARRAY['AC','Fridge','Washing machine','Geyser','Microwave'])[1 + i % 5],
    CURRENT_DATE + 1, (ARRAY['morning','noon','afternoon','evening'])[1 + (i-1)/3]
  FROM generate_series(1,10) i;
INSERT INTO schedule (technician_id, visit_date, slot, visit_id, state)
  SELECT 1 + (id-1) % 3, visit_date, slot, id, 'tentative' FROM visits;
INSERT INTO waiting_list (id, customer_id, appliance, slot) VALUES
  (1,11,'AC','noon'), (2,12,'Fridge','noon'), (3,13,'Geyser','evening'), (4,14,'AC','morning');
