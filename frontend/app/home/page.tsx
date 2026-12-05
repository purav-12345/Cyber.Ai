'use client'
import { useEffect, useState } from 'react';
import axios from 'axios';
import { API_BASE_URL } from '@/lib/config'

export default function Home() {
    const [data, setData] = useState(null);

    useEffect(() => {
        const fetchData = async () => {
            const response = await axios.get(`${API_BASE_URL}/`);
            setData(response.data);
        };

        fetchData();
    }, []);

    return (
        <div>
            <h1>Data from FastAPI</h1>
            <pre>{JSON.stringify(data, null, 2)}</pre>
        </div>
    );
}
